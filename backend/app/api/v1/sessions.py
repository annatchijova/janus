"""
POST /api/v1/sessions          — execute full pipeline, return DiucpResult
GET  /api/v1/sessions/{id}     — read one session (ground truth, no narrative)
GET  /api/v1/sessions          — paginated list with optional filters

Pipeline contract (POST):
1. Determinism: same (case_id, decision_path, events, prior_consistency) → same trace_hash.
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
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.case_adapter import JanusCase, load_cases_dir
from ...core.context_graph import parse_context_graph, ContextGraphSchemaError, ContextGraphVersionError
from ...core.decision_trace import DecisionTrace
from ...core.event_normalizer import (
    RawEvent, RawEventType,
    normalize as _normalize_event,
    NormalizationError,
)
from ...core.noise_model import compute_noise_metrics
from ...core.risk_tier import tier_from_diucp
from ...core.schema_version import DIUCP_SPEC_VERSION
from ...core.scoring import EventRecord
from ...db import get_db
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

@dataclass
class _AuditEntry:
    """Audit record for one input event (including dropped ones)."""
    event_index: int
    raw_event_type: str
    normalized_event_type: str | None   # None when status=DROPPED
    normalization_status: str           # "normalized" | "passthrough" | "dropped"
    payload: dict
    offset_ms: int


# ---------------------------------------------------------------------------
# Internal — per-event normalization with full audit trail
# ---------------------------------------------------------------------------

def _normalize_events(
    events_in: list[RawEventIn],
    strict: bool = False,
) -> tuple[list[EventRecord], int, list[_AuditEntry]]:
    """
    Convert API event list to canonical EventRecord list.

    Processes one event at a time (not batch) to support per-event audit logging.

    Three paths per event:
    1. RawEventType string → normalize() → EventRecord (NORMALIZED)
    2. Canonical EventType string → EventRecord directly (PASSTHROUGH)
    3. Unknown string → DROPPED; counted as invalid

    Navigation noise (SCROLL) maps through path 1 → normalize() returns None → DROPPED.
    SCROLL is not counted as "invalid" since it is a known, intentionally-dropped type.

    Returns:
        (canonical_events, invalid_count, audit_entries)
        canonical_events: sorted by offset_ms
        invalid_count: events dropped due to truly unknown raw_type
        audit_entries: one entry per input event (including dropped ones)
    """
    canonical_events: list[EventRecord] = []
    invalid_count = 0
    unknown_types: list[str] = []
    audit_entries: list[_AuditEntry] = []

    for i, ev_in in enumerate(events_in):
        # --- Path 1: try RawEventType normalization ---
        try:
            raw_type = RawEventType(ev_in.raw_type)
            raw_event = RawEvent(
                raw_type=raw_type,
                offset_ms=ev_in.offset_ms,
                payload=ev_in.payload,
            )
            try:
                canonical = _normalize_event(raw_event)
            except NormalizationError:
                # Valid RawEventType but normalization failed (e.g. BUTTON_CLICK
                # with missing/invalid button_category). Treat as invalid.
                invalid_count += 1
                unknown_types.append(ev_in.raw_type)
                audit_entries.append(_AuditEntry(
                    event_index=i,
                    raw_event_type=ev_in.raw_type,
                    normalized_event_type=None,
                    normalization_status="dropped",
                    payload=ev_in.payload,
                    offset_ms=ev_in.offset_ms,
                ))
                continue

            if canonical is None:
                # Navigation noise (e.g. SCROLL) — intentionally dropped,
                # NOT counted as invalid (it's a known, correctly-handled type).
                audit_entries.append(_AuditEntry(
                    event_index=i,
                    raw_event_type=ev_in.raw_type,
                    normalized_event_type=None,
                    normalization_status="dropped",
                    payload=ev_in.payload,
                    offset_ms=ev_in.offset_ms,
                ))
            else:
                canonical_events.append(canonical)
                audit_entries.append(_AuditEntry(
                    event_index=i,
                    raw_event_type=ev_in.raw_type,
                    normalized_event_type=canonical.event_type.value,
                    normalization_status="normalized",
                    payload=ev_in.payload,
                    offset_ms=ev_in.offset_ms,
                ))
            continue

        except ValueError:
            pass  # not a valid RawEventType — try Path 2

        # --- Path 2: try canonical EventType passthrough ---
        try:
            event_type = EventType(ev_in.raw_type)
            record = EventRecord(
                event_type=event_type,
                offset_ms=ev_in.offset_ms,
                payload=ev_in.payload,
            )
            canonical_events.append(record)
            audit_entries.append(_AuditEntry(
                event_index=i,
                raw_event_type=ev_in.raw_type,
                normalized_event_type=event_type.value,
                normalization_status="passthrough",
                payload=ev_in.payload,
                offset_ms=ev_in.offset_ms,
            ))
            continue
        except ValueError:
            pass  # not a valid EventType either

        # --- Path 3: truly unknown ---
        invalid_count += 1
        unknown_types.append(ev_in.raw_type)
        audit_entries.append(_AuditEntry(
            event_index=i,
            raw_event_type=ev_in.raw_type,
            normalized_event_type=None,
            normalization_status="dropped",
            payload=ev_in.payload,
            offset_ms=ev_in.offset_ms,
        ))

    if strict and invalid_count > 0:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unknown event type(s) in strict mode: {unknown_types}. "
                "Set JANUS_EVENT_VALIDATION_MODE=soft to drop unknown events silently."
            ),
        )

    # Sort by offset_ms to preserve temporal order
    canonical_events.sort(key=lambda e: e.offset_ms)
    return canonical_events, invalid_count, audit_entries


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
        if existing is not None:
            # Replay original response — no re-scoring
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
                invalid_event_count=0,
                noise_metrics=NoiseMetrics(
                    total_events_received=0,
                    canonical_event_count=0,
                    invalid_event_count=0,
                    invalid_event_rate="0",
                    session_truncated=False,
                    ui_dropoff_risk="LOW",
                    missing_event_probability="0",
                    validity_flags=["VALID"],
                ),
            )

    # 2. Resolve case
    case = cases.get(request.case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Case '{request.case_id}' not found.")

    # 3. Validate decision_path against case branches
    if request.decision_path not in case.decision_tree and request.decision_path != "NONE":
        valid_paths = sorted(case.decision_tree.keys()) + ["NONE"]
        raise HTTPException(
            status_code=422,
            detail=f"decision_path '{request.decision_path}' is not a valid branch for case "
                   f"'{request.case_id}'. Valid: {valid_paths}",
        )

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

    # 6. Compute context_snapshot_hash — links audit entries to scoring context
    context_snapshot_hash = hashlib.sha256(
        json_module.dumps(
            case.context_graph_raw, sort_keys=True, ensure_ascii=False
        ).encode()
    ).hexdigest()

    # 7. Build case_branches in scoring format
    case_branches = case.to_scoring_branches()

    # 8. Parse prior_consistency
    prior_consistency: Decimal | None = None
    if request.prior_consistency is not None:
        try:
            prior_consistency = Decimal(request.prior_consistency)
        except Exception:
            raise HTTPException(
                status_code=422,
                detail=f"prior_consistency '{request.prior_consistency}' is not a valid Decimal.",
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
    session_id = uuid.uuid4()
    trace = DecisionTrace.build(
        session_id=session_id,
        case_id=case.case_id,
        case_hash=case.sha256,
        events=canonical_events,
        decision_path=request.decision_path,
        case_branches=case_branches,
        context_graph=context_graph,
        prior_consistency=prior_consistency,
    )

    # 11. Extract DiucpResult and risk tier
    diucp_result = trace.axis_values
    risk_tier = tier_from_diucp(diucp_result.diucp)

    # 12. Persist to DB — state machine: CREATED → SUBMITTED → SCORED
    try:
        decision_path_enum = DecisionPath(request.decision_path)
    except ValueError:
        decision_path_enum = DecisionPath.NONE

    session_record = SimulationSession(
        id=session_id,
        user_id=uuid.UUID(request.user_id) if _is_uuid(request.user_id) else None,
        case_id=case.case_id,
        case_hash=case.sha256,
        status=SessionStatus.SCORED,
        decision_path=decision_path_enum,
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
        engine_version=trace.engine_version,
        trace_version=trace.trace_version,
    )
    db.add(session_record)

    # Canonical events → SessionEvent table
    for event in canonical_events:
        db.add(SessionEvent(
            session_id=session_id,
            event_type=event.event_type,
            offset_ms=event.offset_ms,
            payload=event.payload,
        ))

    # All input events → EventAuditLog table (including dropped ones)
    for entry in audit_entries:
        db.add(EventAuditLog(
            session_id=session_id,
            event_index=entry.event_index,
            raw_event_type=entry.raw_event_type,
            normalized_event_type=entry.normalized_event_type,
            normalization_status=NormalizationStatus(entry.normalization_status),
            payload_json=entry.payload,
            offset_ms=entry.offset_ms,
            context_snapshot_hash=context_snapshot_hash,
        ))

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


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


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
        select(SimulationSession).where(SimulationSession.id == sid)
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
    company_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = _DEFAULT_PAGE_SIZE,
    db: AsyncSession = Depends(get_db),
) -> SessionListV1Response:
    """
    Paginated list of sessions.

    Filters:
    - company_id (UUID string): restrict to one company tenant
    - status: filter by SessionStatus value (e.g. "scored", "reported")
    - page / page_size: 1-based pagination, page_size capped at 100
    """
    # Validate pagination
    if page < 1:
        raise HTTPException(status_code=422, detail="page must be >= 1")
    page_size = min(max(1, page_size), _MAX_PAGE_SIZE)
    offset = (page - 1) * page_size

    # Build base filter conditions
    filters = []

    if company_id is not None:
        try:
            cid = uuid.UUID(company_id)
        except ValueError:
            raise HTTPException(
                status_code=422, detail=f"Invalid company_id: '{company_id}'"
            )
        filters.append(SimulationSession.company_id == cid)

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
        .order_by(SimulationSession.started_at.desc())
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
