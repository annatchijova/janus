"""
POST /api/v1/sessions          — execute full pipeline, return DiucpResult
GET  /api/v1/sessions/{id}     — read one session (ground truth, no narrative)
GET  /api/v1/sessions          — paginated list with optional filters

Pipeline contract (POST):
1. Determinism: same (case_id, decision_path, events) + same DB history → same trace_hash.
   behavioral_consistency is derived from DB (Fase 4-A.3) — score changes as history grows.
2. No enrichment: the API does not infer, interpolate, or patch the event stream.
3. Decision final = event stream: decision_path is validated against case branches,
   then passed unchanged into the scoring engine.
4. No floats: all Decimal fields serialized as strings.
5. Audit: every input event is stored in EventAuditLog (including dropped ones).
6. Noise: stream quality assessed and surfaced in noise_metrics.

3-layer separation (enforced at API surface):
- Core truth  → GET /sessions/{id} (stored DiucpResult, immutable after SCORED)
- API view    → GET /sessions (paginated, filterable)
- Narrative   → GET /sessions/{id}/report (explanation + LLM narration)
"""
from __future__ import annotations

import hashlib
import json as json_module
import logging
import uuid
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.case_adapter import JanusCase, load_cases_dir
from ...core.context_graph import parse_context_graph, ContextGraphSchemaError, ContextGraphVersionError
from ...core.consistency import compute_behavioral_consistency, N_SESSIONS_WINDOW
from ...core.decision_trace import DecisionTrace
from ...core.diucp_config import DEFAULT_CONFIG
from ...core.audit import chain_event_audit_hashes
from ...core.branch_resolution import NO_DECISION, resolve_branch
from ...core.event_processing import normalize_events, AuditEntry
from ...core.noise_model import compute_noise_metrics
from ...core.risk_tier import tier_from_diucp
from ...core.schema_version import DIUCP_SPEC_VERSION
from ...core.scoring import EventRecord
from ...core.state_machine import apply_transition
from ...db import get_db
from .clerk_auth import require_org_admin
from ...models.company import Company
from ...models.event_audit import EventAuditLog, NormalizationStatus
from ...models.session import DecisionPath, SessionStatus, SimulationSession, SessionEvent, EventType
from .schemas import (
    DiucpAxes, NoiseMetrics, RawEventIn,
    SessionCreateRequest, SessionCreateResponse,
    SessionListItem, SessionListResponse, SessionResponse,
)
from .schemas_v1 import (
    ContextSnapshotV1, DiucpResultV1, EventSummaryV1,
    PublicSessionV1, ReportStatusV1, SessionAuditV1,
    SessionListItemV1, SessionListV1Response, SessionMetadataV1,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sessions", tags=["sessions"])


# ---------------------------------------------------------------------------
# Dependency — case registry (shared with cases.py)
# ---------------------------------------------------------------------------

def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


# ---------------------------------------------------------------------------
# Internal — audit entry (raw event → normalized event mapping record)
# ---------------------------------------------------------------------------

# Backward-compat aliases — canonical implementation in core.event_processing
_AuditEntry = AuditEntry
_normalize_events = normalize_events


# ---------------------------------------------------------------------------
# Internal — reconstruct noise metrics from audit logs (for replay)
# ---------------------------------------------------------------------------

async def _noise_from_audit_logs(
    db: AsyncSession, session_id: uuid.UUID
) -> "compute_noise_metrics.__class__":
    """
    Reconstruct noise metrics from EventAuditLog for idempotent replay.
    Returns real metrics, not fabricated zeros.

    Invalid = DROPPED events whose raw_event_type is NOT a known RawEventType.
    Known RawEventTypes that normalize to None (e.g. SCROLL) are intentional
    drops, not invalid. BUTTON_CLICK with bad payload is a valid RawEventType
    that failed normalization — counted as invalid.
    """
    from ...core.event_normalizer import RawEventType
    from ...core.scoring import EventRecord as _ER

    # Build set of known raw types (lowercase values from enum)
    _KNOWN_RAW_TYPES: set[str] = {rt.value for rt in RawEventType}

    audit_result = await db.execute(
        select(EventAuditLog).where(EventAuditLog.session_id == session_id)
    )
    audit_logs = audit_result.scalars().all()
    total = len(audit_logs)

    # Count invalid: DROPPED entries where the raw_event_type is either
    # (a) not a known RawEventType (Path 3: truly unknown), or
    # (b) a known RawEventType but normalized_event_type is None AND it's not
    #     an intentionally-dropped type like SCROLL (Path 2: NormalizationError).
    _INTENTIONAL_DROP_TYPES: set[str] = {RawEventType.SCROLL.value}
    invalid = 0
    for a in audit_logs:
        if a.normalization_status != NormalizationStatus.DROPPED:
            continue
        if a.raw_event_type not in _KNOWN_RAW_TYPES:
            # Path 3: truly unknown raw type
            invalid += 1
        elif a.raw_event_type not in _INTENTIONAL_DROP_TYPES:
            # Path 2: known raw type but normalization failed (e.g. bad payload)
            invalid += 1

    # Reconstruct canonical events for noise model.
    # Events whose normalized_event_type no longer matches a current EventType
    # enum value are counted as lost (schema drift between write and read).
    canonical = []
    lost_count = 0
    for a in audit_logs:
        if a.normalized_event_type is not None:
            try:
                canonical.append(_ER(
                    event_type=EventType(a.normalized_event_type),
                    offset_ms=a.offset_ms,
                    payload=a.payload_json or {},
                ))
            except ValueError:
                lost_count += 1
    if lost_count:
        logger.warning(
            "session %s: %d audit log event(s) have normalized_event_type "
            "values not in current EventType enum (schema drift)",
            session_id, lost_count,
        )
    return compute_noise_metrics(
        session_id=str(session_id),
        canonical_events=canonical,
        invalid_event_count=invalid,
        total_events_received=total,
    )


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.post("", response_model=SessionCreateResponse, status_code=201)
async def create_session(
    request: SessionCreateRequest,
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
) -> SessionCreateResponse:
    """
    Execute the full simulation pipeline for one participant session.

    The trace_hash in the response is deterministic: calling this endpoint
    twice with identical inputs produces the same hash. Use it to verify
    replay integrity.

    Idempotency-Key header: a second request with the same key replays the
    original response without re-scoring.

    Event validation: controlled by JANUS_EVENT_VALIDATION_MODE.
    - soft (default): unknown event types dropped, counted in noise_metrics.
    - strict: unknown event types return 422.
    """
    # 1. Idempotency check — look up existing session before doing any work
    if idempotency_key is not None:
        existing_result = await db.execute(
            select(SimulationSession).where(
                SimulationSession.idempotency_key == idempotency_key
            )
        )
        existing = existing_result.scalar_one_or_none()
        # SEGURIDAD (Hallazgo 2): solo se replica si el request coincide con la
        # sesión almacenada (mismo case_id). Sin este binding, un caller que
        # reutilice/adivine un Idempotency-Key ajeno recibiría el resultado de
        # OTRA sesión. Si no coincide, se ignora el replay y se procesa fresco.
        if existing is not None and existing.case_id == request.case_id:
            # Replay original response — no re-scoring.
            # Reconstruct noise metrics from audit logs (not fabricated zeros).
            replay_noise = await _noise_from_audit_logs(db, existing.id)
            risk_tier = tier_from_diucp(existing.diucp or Decimal("0"))
            return SessionCreateResponse(
                session_id=str(existing.id),
                case_id=existing.case_id,
                diucp=DiucpAxes(
                    verification_depth=existing.verification_depth or 0,
                    action_safety=existing.action_safety or 0,
                    context_sensitivity=str(existing.context_sensitivity or "0"),
                    behavioral_consistency=(
                        str(existing.behavioral_consistency)
                        if existing.behavioral_consistency is not None else None
                    ),
                    silent_system_failure=bool(existing.silent_system_failure),
                    diucp=str(existing.diucp or "0"),
                ),
                behavioral_profile=existing.behavioral_profile.value if existing.behavioral_profile else "",
                risk_tier=risk_tier.value,
                trace_hash=existing.trace_hash or "",
                engine_version=existing.engine_version or "",
                invalid_event_count=replay_noise.invalid_event_count,
                noise_metrics=NoiseMetrics(
                    total_events_received=replay_noise.total_events_received,
                    canonical_event_count=replay_noise.canonical_event_count,
                    invalid_event_count=replay_noise.invalid_event_count,
                    invalid_event_rate=replay_noise.invalid_event_rate,
                    session_truncated=replay_noise.session_truncated,
                    ui_dropoff_risk=replay_noise.ui_dropoff_risk,
                    missing_event_probability=replay_noise.missing_event_probability,
                    validity_flags=replay_noise.validity_flags,
                ),
            )

    # 2. Resolve case
    case = cases.get(request.case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Case '{request.case_id}' not found.")

    # 3. The branch is resolved from the events after normalization (step 4a).
    #    request.decision_path is no longer validated or trusted: the browser
    #    picked it by exact match against branch.trigger, which no compound
    #    trigger can satisfy, so a verified action was submitted as the
    #    unverified branch and accepted here without complaint.

    # 4. Parse and validate context_graph
    try:
        context_graph = parse_context_graph(case.context_graph_raw)
    except (ContextGraphSchemaError, ContextGraphVersionError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Case '{request.case_id}' has an invalid context_graph: {exc}",
        )

    # 5. Normalize event stream — produces canonical events + audit trail
    strict_mode = settings.event_validation_mode == "strict"
    canonical_events, invalid_event_count, audit_entries = _normalize_events(
        request.events, strict=strict_mode
    )

    # 5a. Resolve the branch from the ordered history (never from the client).
    resolution = resolve_branch(case.decision_tree, canonical_events)
    resolved_path = resolution.branch if resolution.scorable else NO_DECISION
    branch_ambiguity = None if resolution.scorable else resolution.reason
    if request.decision_path is not None and request.decision_path != resolution.branch:
        logger.info(
            "branch_resolution_disagreement case=%s client=%s server=%s candidates=%s",
            case.case_id, request.decision_path, resolution.branch, resolution.candidates,
        )

    # 6. Compute context_snapshot_hash — links audit entries to scoring context
    def _decimal_default(o: object) -> str:
        if isinstance(o, Decimal):
            return str(o)
        raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")

    context_snapshot_hash = hashlib.sha256(
        json_module.dumps(
            case.context_graph_raw, sort_keys=True, ensure_ascii=False,
            default=_decimal_default,
        ).encode()
    ).hexdigest()

    # 7. Build case_branches in scoring format
    case_branches = case.to_scoring_branches()

    # 8. SEGURIDAD (revisión multi-tenant, Hallazgo 2): este endpoint NO tiene
    #    autenticación (flujo demo público). Por eso NO se puede confiar en el
    #    user_id del body para enlazar la sesión a un usuario registrado ni para
    #    leer su historial: un caller no autenticado podría pasar el user_id de
    #    una víctima registrada y (a) filtrar su behavioral_consistency derivada
    #    del historial, y (b) envenenar su historial atribuyéndole esta sesión.
    #    El tráfico legítimo del demo usa UUIDs aleatorios (no registrados), que
    #    ya resultaban anónimos; solo se neutraliza el caso de impersonación.
    #    → Toda sesión creada acá es ANÓNIMA (sin user_id, sin company_id, sin
    #    consistencia por historial). El historial de usuario autenticado, si se
    #    quiere, debe ir por un endpoint con auth (Clerk) que use la identidad
    #    del JWT, no un id del body.
    user_uuid: uuid.UUID | None = None
    user_company_id: uuid.UUID | None = None

    prior_consistency: Decimal | None = None
    if user_uuid is not None:
        prior_result = await db.execute(
            select(SimulationSession.diucp)
            .where(
                SimulationSession.user_id == user_uuid,
                SimulationSession.status.in_([
                    SessionStatus.SCORED,
                    SessionStatus.REPORTED,
                    SessionStatus.COMPLETED,
                ]),
                SimulationSession.diucp.is_not(None),
            )
            # id como desempate: dos sesiones con el mismo started_at no deben
            # hacer la ventana (membresía en el borde del LIMIT + orden) no
            # determinista — behavioral_consistency debe ser reproducible.
            .order_by(SimulationSession.started_at.desc(), SimulationSession.id.desc())
            .limit(N_SESSIONS_WINDOW)
        )
        prior_scores = [
            Decimal(str(row)) for row in prior_result.scalars().all()
            if row is not None
        ]
        prior_consistency = compute_behavioral_consistency(
            prior_scores,
            reference_std=DEFAULT_CONFIG.consistency_reference_std,
        )

    # 9. Compute noise metrics (stream quality assessment)
    total_events_received = len(request.events)
    noise = compute_noise_metrics(
        session_id="",  # session_id not yet allocated — filled in below
        canonical_events=canonical_events,
        invalid_event_count=invalid_event_count,
        total_events_received=total_events_received,
    )

    # 10. Build DecisionTrace — calls score_session() internally.
    #     Do NOT call score_session() separately; trace.axis_values IS the DiucpResult.
    #     Pass DEFAULT_CONFIG so scoring uses injected weights (not module defaults)
    #     and config_hash is stored for later replay verification.
    session_id = uuid.uuid4()
    trace = DecisionTrace.build(
        session_id=session_id,
        case_id=case.case_id,
        case_hash=case.sha256,
        events=canonical_events,
        decision_path=resolved_path,
        case_branches=case_branches,
        context_graph=context_graph,
        prior_consistency=prior_consistency,
        config=DEFAULT_CONFIG,
    )

    # 11. Extract DiucpResult and risk tier
    # Pass same config so tier thresholds are consistent with the scoring weights.
    diucp_result = trace.axis_values
    risk_tier = tier_from_diucp(diucp_result.diucp, config=DEFAULT_CONFIG)

    # 12. Persist to DB — session is created as SUBMITTED (in-memory only,
    #     never committed alone) and transitions to SCORED within the same
    #     savepoint. The DB sees SCORED or nothing (atomic).
    try:
        decision_path_enum = DecisionPath(resolved_path)
    except ValueError:
        decision_path_enum = DecisionPath.NONE

    session_record = SimulationSession(
        id=session_id,
        user_id=user_uuid,
        company_id=user_company_id,  # tenant tag para aislamiento (None si anónima)
        case_id=case.case_id,
        case_hash=case.sha256,
        status=SessionStatus.SUBMITTED,
        decision_path=decision_path_enum,
        branch_ambiguity=branch_ambiguity,
        idempotency_key=idempotency_key,
        verification_depth=diucp_result.verification_depth,
        action_safety=diucp_result.action_safety,
        context_sensitivity=diucp_result.context_sensitivity,
        behavioral_consistency=diucp_result.behavioral_consistency,
        silent_system_failure=diucp_result.silent_system_failure,
        diucp=diucp_result.diucp,
        behavioral_profile=diucp_result.behavioral_profile,
        path_entropy=diucp_result.path_entropy,
        hesitation_count=diucp_result.hesitation_count,
        channel_switch_count=diucp_result.channel_switch_count,
        context_retrievals=diucp_result.context_retrievals,
        decoy_interaction=diucp_result.decoy_interaction,
        time_to_first_action_ms=diucp_result.time_to_first_action_ms,
        time_to_decision_ms=diucp_result.time_to_decision_ms,
        trace_hash=trace.trace_hash,
        config_hash=trace.config_hash,
        engine_version=trace.engine_version,
        trace_version=trace.trace_version,
    )
    # Use savepoint so IntegrityError rollback doesn't invalidate the session.
    try:
        async with db.begin_nested():
            db.add(session_record)
            await db.flush()

            for event in canonical_events:
                db.add(SessionEvent(
                    session_id=session_id,
                    event_type=event.event_type,
                    offset_ms=event.offset_ms,
                    payload=event.payload,
                ))

            # Hash chain por sesión: la cadena nace completa en esta transacción
            chain_hashes = chain_event_audit_hashes(
                session_id, audit_entries, context_snapshot_hash
            )
            for entry, (prev_hash, entry_hash, entry_hmac) in zip(audit_entries, chain_hashes):
                db.add(EventAuditLog(
                    session_id=session_id,
                    event_index=entry.event_index,
                    raw_event_type=entry.raw_event_type,
                    normalized_event_type=entry.normalized_event_type,
                    normalization_status=NormalizationStatus(entry.normalization_status),
                    payload_json=entry.payload,
                    offset_ms=entry.offset_ms,
                    context_snapshot_hash=context_snapshot_hash,
                    prev_hash=prev_hash,
                    entry_hash=entry_hash,
                    entry_hmac=entry_hmac,
                ))

            # All inserts succeeded — transition SUBMITTED → SCORED.
            apply_transition(session_record, SessionStatus.SCORED)

    except IntegrityError:
        # UNIQUE(idempotency_key) violated — concurrent race. Treat as replay.
        # Savepoint rolled back; outer session is still usable.
        if idempotency_key is not None:
            existing_result = await db.execute(
                select(SimulationSession).where(
                    SimulationSession.idempotency_key == idempotency_key
                )
            )
            existing = existing_result.scalar_one_or_none()
            if existing is not None:
                race_noise = await _noise_from_audit_logs(db, existing.id)
                risk_tier = tier_from_diucp(existing.diucp or Decimal("0"))
                return SessionCreateResponse(
                    session_id=str(existing.id),
                    case_id=existing.case_id,
                    diucp=DiucpAxes(
                        verification_depth=existing.verification_depth or 0,
                        action_safety=existing.action_safety or 0,
                        context_sensitivity=str(existing.context_sensitivity or "0"),
                        behavioral_consistency=(
                            str(existing.behavioral_consistency)
                            if existing.behavioral_consistency is not None else None
                        ),
                        silent_system_failure=bool(existing.silent_system_failure),
                        diucp=str(existing.diucp or "0"),
                    ),
                    behavioral_profile=existing.behavioral_profile.value if existing.behavioral_profile else "",
                    risk_tier=risk_tier.value,
                    trace_hash=existing.trace_hash or "",
                    engine_version=existing.engine_version or "",
                    invalid_event_count=race_noise.invalid_event_count,
                    noise_metrics=NoiseMetrics(
                        total_events_received=race_noise.total_events_received,
                        canonical_event_count=race_noise.canonical_event_count,
                        invalid_event_count=race_noise.invalid_event_count,
                        invalid_event_rate=race_noise.invalid_event_rate,
                        session_truncated=race_noise.session_truncated,
                        ui_dropoff_risk=race_noise.ui_dropoff_risk,
                        missing_event_probability=race_noise.missing_event_probability,
                        validity_flags=race_noise.validity_flags,
                    ),
                )
        raise HTTPException(status_code=409, detail="Conflict")

    # Savepoint succeeded — commit the outer transaction.
    await db.commit()

    # 13. Build response
    diucp_response = DiucpAxes(
        verification_depth=diucp_result.verification_depth,
        action_safety=diucp_result.action_safety,
        context_sensitivity=str(diucp_result.context_sensitivity),
        behavioral_consistency=(
            str(diucp_result.behavioral_consistency)
            if diucp_result.behavioral_consistency is not None
            else None
        ),
        silent_system_failure=diucp_result.silent_system_failure,
        diucp=str(diucp_result.diucp),
    )

    noise_response = NoiseMetrics(
        total_events_received=noise.total_events_received,
        canonical_event_count=noise.canonical_event_count,
        invalid_event_count=noise.invalid_event_count,
        invalid_event_rate=noise.invalid_event_rate,
        session_truncated=noise.session_truncated,
        ui_dropoff_risk=noise.ui_dropoff_risk,
        missing_event_probability=noise.missing_event_probability,
        validity_flags=noise.validity_flags,
    )

    return SessionCreateResponse(
        session_id=str(session_id),
        case_id=case.case_id,
        diucp=diucp_response,
        behavioral_profile=diucp_result.behavioral_profile.value,
        risk_tier=risk_tier.value,
        trace_hash=trace.trace_hash,
        engine_version=trace.engine_version,
        invalid_event_count=invalid_event_count,
        noise_metrics=noise_response,
    )


# ---------------------------------------------------------------------------
# Event classification sets (for EventSummaryV1 computation)
# ---------------------------------------------------------------------------

# Events that contribute to the verification axis
_VERIFICATION_EVENT_TYPES: frozenset[EventType] = frozenset({
    EventType.HOVER_LINK,
    EventType.HOVER_SENDER,
    EventType.HOVER_ATTACHMENT,
    EventType.INSPECT_HEADERS,
    EventType.CONTEXT_RETRIEVAL,
    EventType.OPEN_TICKET,
    EventType.CHANNEL_SWITCH,
    EventType.VERIFY_EXTERNAL,
})

# Implicit events — unconstrained behavior, highest forensic value
_IMPLICIT_EVENT_TYPES: frozenset[EventType] = frozenset({
    EventType.HOVER_LINK,
    EventType.HOVER_SENDER,
    EventType.HOVER_ATTACHMENT,
    EventType.CLICK_LINK,
    EventType.CHANNEL_SWITCH,
    EventType.ABANDON_SESSION,
    EventType.SILENT_CLOSE,
    EventType.DECOY_INTERACTION,
})


# ---------------------------------------------------------------------------
# Internal helpers for GET endpoints
# ---------------------------------------------------------------------------

def _session_to_diucp_axes(s: SimulationSession) -> DiucpAxes | None:
    """Build DiucpAxes from a stored session. Returns None if not yet scored."""
    if s.diucp is None:
        return None
    return DiucpAxes(
        verification_depth=s.verification_depth or 0,
        action_safety=s.action_safety or 0,
        context_sensitivity=str(s.context_sensitivity or "0"),
        behavioral_consistency=(
            str(s.behavioral_consistency) if s.behavioral_consistency is not None else None
        ),
        silent_system_failure=bool(s.silent_system_failure),
        diucp=str(s.diucp),
    )


def _session_to_diucp_result_v1(s: SimulationSession) -> DiucpResultV1 | None:
    """Build DiucpResultV1 from a stored session. None if not scored."""
    if s.diucp is None:
        return None
    return DiucpResultV1(
        spec_version=s.engine_version or DIUCP_SPEC_VERSION,
        verification_depth=s.verification_depth or 0,
        action_safety=s.action_safety or 0,
        context_sensitivity=str(s.context_sensitivity or "0"),
        behavioral_consistency=(
            str(s.behavioral_consistency) if s.behavioral_consistency is not None else None
        ),
        silent_system_failure=bool(s.silent_system_failure),
        diucp=str(s.diucp),
        behavioral_profile=(
            s.behavioral_profile.value if s.behavioral_profile else ""
        ),
        risk_tier=_risk_tier_str(s),
    )


def _compute_event_summary(events: list[SessionEvent]) -> EventSummaryV1:
    """Aggregate event stream into EventSummaryV1 signal counts."""
    total = len(events)
    has_submit = any(e.event_type == EventType.DECISION_SUBMIT for e in events)
    verification = sum(
        1 for e in events if e.event_type in _VERIFICATION_EVENT_TYPES
    )
    implicit = sum(
        1 for e in events if e.event_type in _IMPLICIT_EVENT_TYPES
    )
    return EventSummaryV1(
        total_canonical=total,
        has_decision_submit=has_submit,
        verification_events=verification,
        implicit_events=implicit,
    )


def _risk_tier_str(s: SimulationSession) -> str:
    if s.diucp is None:
        return "UNSCORED"
    return tier_from_diucp(Decimal(str(s.diucp))).value


def _iso(dt) -> str | None:  # type: ignore[type-arg]
    return dt.isoformat() if dt is not None else None


# ---------------------------------------------------------------------------
# GET /sessions/{session_id}
# ---------------------------------------------------------------------------

@router.get("/{session_id}", response_model=PublicSessionV1)
async def get_session(
    session_id: str,
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> PublicSessionV1:
    """
    Return stored session resource (public schema v1).

    Returns the stable customer-facing contract. Schema version is pinned at
    1.0.0 — consumers should check schema_version before parsing.

    Separation contract:
    - diucp_result: immutable after SCORED. Cannot be changed by report generation.
    - event_summary: aggregated signals, not raw event flood.
    - audit.trace_hash: use POST /sessions/{id}/replay to verify determinism.
    - report_status: GET /sessions/{id}/report for the narrative.
    """
    try:
        sid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid session_id: '{session_id}'")

    result = await db.execute(
        select(SimulationSession)
        .where(SimulationSession.id == sid)
        .where(SimulationSession.company_id == company.id)
    )
    session = result.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")

    # Fetch all canonical events (for EventSummaryV1)
    events_result = await db.execute(
        select(SessionEvent)
        .where(SessionEvent.session_id == sid)
        .order_by(SessionEvent.offset_ms)
    )
    events = events_result.scalars().all()

    return PublicSessionV1(
        session_metadata=SessionMetadataV1(
            session_id=str(session.id),
            case_id=session.case_id,
            status=session.status.value,
            decision_path=(
                session.decision_path.value if session.decision_path else "NONE"
            ),
            started_at=_iso(session.started_at) or "",
            completed_at=_iso(session.completed_at),
        ),
        diucp_result=_session_to_diucp_result_v1(session),
        event_summary=_compute_event_summary(list(events)),
        context_snapshot=ContextSnapshotV1(
            case_hash=session.case_hash,
        ),
        report_status=ReportStatusV1(
            is_reported=session.status.value == "reported",
            report_generated_at=_iso(session.report_generated_at),
        ),
        audit=SessionAuditV1(
            trace_hash=session.trace_hash,
            engine_version=session.engine_version,
        ),
    )


# ---------------------------------------------------------------------------
# GET /sessions
# ---------------------------------------------------------------------------

_DEFAULT_PAGE_SIZE = 20
_MAX_PAGE_SIZE = 100


@router.get("", response_model=SessionListV1Response)
async def list_sessions(
    user_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = _DEFAULT_PAGE_SIZE,
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> SessionListV1Response:
    """
    Paginated list of sessions.

    Company is determined from the authenticated JWT — admins see only their own
    company's sessions.

    Filters:
    - user_id (UUID string): restrict to one participant's sessions
    - status: filter by SessionStatus value (e.g. "scored", "reported")
    - page / page_size: 1-based pagination, page_size capped at 100
    """
    # Validate pagination
    if page < 1:
        raise HTTPException(status_code=422, detail="page must be >= 1")
    page_size = min(max(1, page_size), _MAX_PAGE_SIZE)
    offset = (page - 1) * page_size

    # Base filter: always scoped to the authenticated company (IDOR prevention)
    filters = [SimulationSession.company_id == company.id]

    if user_id is not None:
        try:
            uid = uuid.UUID(user_id)
        except ValueError:
            raise HTTPException(
                status_code=422, detail=f"Invalid user_id: '{user_id}'"
            )
        filters.append(SimulationSession.user_id == uid)

    if status is not None:
        try:
            status_enum = SessionStatus(status)
        except ValueError:
            valid = [s.value for s in SessionStatus]
            raise HTTPException(
                status_code=422,
                detail=f"Invalid status '{status}'. Valid values: {valid}",
            )
        filters.append(SimulationSession.status == status_enum)

    # Count total (single query)
    count_result = await db.execute(
        select(func.count()).select_from(SimulationSession).where(*filters)
    )
    total: int = count_result.scalar_one()

    # Fetch page
    rows_result = await db.execute(
        select(SimulationSession)
        .where(*filters)
        # id como desempate: sin él, empates de started_at hacen el orden
        # inestable entre páginas → filas salteadas o duplicadas al paginar.
        .order_by(SimulationSession.started_at.desc(), SimulationSession.id.desc())
        .offset(offset)
        .limit(page_size)
    )
    sessions = rows_result.scalars().all()

    items = [
        SessionListItemV1(
            session_id=str(s.id),
            case_id=s.case_id,
            status=s.status.value,
            behavioral_profile=(
                s.behavioral_profile.value if s.behavioral_profile else None
            ),
            risk_tier=_risk_tier_str(s),
            diucp=str(s.diucp) if s.diucp is not None else None,
            started_at=_iso(s.started_at) or "",
            completed_at=_iso(s.completed_at),
        )
        for s in sessions
    ]

    return SessionListV1Response(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=(offset + len(items)) < total,
    )
