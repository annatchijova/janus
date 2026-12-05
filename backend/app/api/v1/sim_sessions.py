"""
POST /api/v1/sim/sessions — token-auth session creation (privacy-preserving flow).

Mirrors the scoring pipeline from POST /api/v1/sessions but:
  - Auth: cookie-based via get_sim_token dependency (no user_id in body)
  - Identity: sets token_id on session, user_id=NULL (CHECK constraint enforced)
  - Replay: by token_id + case_id (ignores body on second attempt)
  - Consistency: behavioral_consistency derived from token's prior sessions
  - Response: minimal — participant sees confirmation, not forensic detail

PRIVACY INVARIANT: The participant's identity is never stored in the session.
The token is opaque and unlinkable to any person. The evaluator cannot map
session results back to individuals.
"""
from __future__ import annotations

import hashlib
import json as json_module
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathlib import Path

from ...config import settings
from ...core.case_adapter import JanusCase, load_cases_dir
from ...core.consistency import compute_behavioral_consistency, N_SESSIONS_WINDOW
from ...core.context_graph import parse_context_graph, ContextGraphSchemaError, ContextGraphVersionError
from ...core.decision_trace import DecisionTrace
from ...core.diucp_config import DEFAULT_CONFIG
from ...core.audit import chain_event_audit_hashes
from ...core.branch_resolution import NO_DECISION, resolve_branch
from ...core.event_processing import normalize_events, AuditEntry
from ...core.noise_model import compute_noise_metrics
from ...core.risk_tier import tier_from_diucp
from ...core.state_machine import apply_transition
from ...db import get_db
from ...telemetry import track
from ...models.assignment import Assignment
from ...models.company import Company
from ...models.event_audit import EventAuditLog, NormalizationStatus
from ...models.session import (
    DecisionPath, SessionStatus, SimulationSession, SessionEvent, EventType,
)
from ...models.simulation_token import SimulationToken
from .schemas import RawEventIn
from .sim_auth import get_sim_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sim", tags=["simulation"])


# ---------------------------------------------------------------------------
# Schemas — minimal participant-facing request/response
# ---------------------------------------------------------------------------

class SimSessionRequest(BaseModel):
    """
    Input to POST /api/v1/sim/sessions.

    case_id: which case the participant is submitting.
    events: raw UI event stream from the frontend.
    decision_path: NOT authoritative. The branch is resolved on the server
        from the ordered events (core.branch_resolution); this field is kept
        only to record a client/server disagreement, which is how a frontend
        regression becomes visible. Optional, and ignored for scoring.

    No user_id — identity comes from the cookie (token).
    """
    case_id: str
    events: list[RawEventIn] = Field(default_factory=list)
    decision_path: str | None = None


class SimSessionResponse(BaseModel):
    """
    Output of POST /api/v1/sim/sessions.

    Minimal — the participant sees confirmation, not forensic detail.
    No DIUCP axes, no behavioral_profile, no trace_hash, no noise_metrics.
    The full forensic data is available via the admin endpoints.
    """
    status: str           # "ok"
    session_id: str
    case_id: str
    case_index: int       # 1-based position in assignment sequence
    cases_total: int
    cases_completed: int  # how many cases completed after this submission
    is_complete: bool     # True if all cases in assignment are now done


# ---------------------------------------------------------------------------
# Dependency — case registry
# ---------------------------------------------------------------------------

def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.post("/sessions", response_model=SimSessionResponse, status_code=201)
async def create_sim_session(
    body: SimSessionRequest,
    token: SimulationToken = Depends(get_sim_token),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> SimSessionResponse:
    """
    Execute the full scoring pipeline for one case, authenticated by cookie.

    Replay semantics: if this token has already completed this case_id,
    the original session is returned. The body is ignored on replay —
    the first submission is the canonical one.

    403 for all auth/authorization failures. No info leakage.
    """
    # 1. Resolve assignment
    result = await db.execute(
        select(Assignment).where(Assignment.id == token.assignment_id)
    )
    assignment = result.scalar_one_or_none()
    if assignment is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # 1.5. Admin approval gate (Company.status, tools/admin.py). This is the
    # gate that actually matters: require_org_admin/require_clerk_user
    # (clerk_auth.py) block the HR dashboard for a pending/suspended
    # company, but say nothing about an employee continuing to take
    # simulations through an already-distributed assignment link — this
    # token-based flow never goes through Clerk auth at all. A company
    # with no company_id on its assignment (legacy/demo data) is not
    # gated here; only assignments tied to a real company are.
    if assignment.company_id is not None:
        company_result = await db.execute(
            select(Company).where(Company.id == assignment.company_id)
        )
        company = company_result.scalar_one_or_none()
        if company is None or company.status != "active":
            raise HTTPException(status_code=403, detail="Forbidden")

    # 2. Validate case_id belongs to this assignment
    if body.case_id not in assignment.case_ids:
        raise HTTPException(status_code=403, detail="Forbidden")

    # 3. Replay check — token_id + case_id uniqueness
    existing_result = await db.execute(
        select(SimulationSession).where(
            SimulationSession.token_id == token.token,
            SimulationSession.case_id == body.case_id,
        )
    )
    existing = existing_result.scalar_one_or_none()
    if existing is not None:
        # Replay — return original result, ignore body
        completed_result = await db.execute(
            select(SimulationSession.case_id).where(
                SimulationSession.token_id == token.token,
                SimulationSession.status.in_([
                    SessionStatus.SCORED,
                    SessionStatus.REPORTED,
                    SessionStatus.COMPLETED,
                ]),
            )
        )
        completed_case_ids = set(completed_result.scalars().all())
        cases_completed = len(completed_case_ids & set(assignment.case_ids))
        cases_total = len(assignment.case_ids)
        case_index = assignment.case_ids.index(body.case_id) + 1

        return SimSessionResponse(
            status="ok",
            session_id=str(existing.id),
            case_id=existing.case_id,
            case_index=case_index,
            cases_total=cases_total,
            cases_completed=cases_completed,
            is_complete=cases_completed >= cases_total,
        )

    # 4. Resolve case
    case = cases.get(body.case_id)
    if case is None:
        # Case is in assignment but file not found — server issue.
        # Still 403 to participant (no info leak).
        raise HTTPException(status_code=403, detail="Forbidden")

    # 5. The branch is resolved from the events, after normalization (step 7a).
    #    The client's decision_path is no longer validated here: it was never
    #    a trustworthy branch key. TokenFlow submitted the raw button code,
    #    which matches no branch in any case, so every invitation session was
    #    rejected with 422.

    # 6. Parse and validate context_graph
    try:
        context_graph = parse_context_graph(case.context_graph_raw)
    except (ContextGraphSchemaError, ContextGraphVersionError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Case '{body.case_id}' has an invalid context_graph: {exc}",
        )

    # 7. Normalize event stream
    strict_mode = settings.event_validation_mode == "strict"
    canonical_events, invalid_event_count, audit_entries = normalize_events(
        body.events, strict=strict_mode
    )

    # 7a. Resolve the branch from the ordered history (never from the client).
    resolution = resolve_branch(case.decision_tree, canonical_events)
    resolved_path = resolution.branch if resolution.scorable else NO_DECISION
    branch_ambiguity = None if resolution.scorable else resolution.reason
    if body.decision_path is not None and body.decision_path != resolution.branch:
        logger.info(
            "branch_resolution_disagreement case=%s client=%s server=%s candidates=%s",
            case.case_id, body.decision_path, resolution.branch, resolution.candidates,
        )

    # 8. Context snapshot hash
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

    # 9. Case branches for scoring
    case_branches = case.to_scoring_branches()

    # 10. Behavioral consistency from this token's prior sessions
    prior_result = await db.execute(
        select(SimulationSession.diucp)
        .where(
            SimulationSession.token_id == token.token,
            SimulationSession.status.in_([
                SessionStatus.SCORED,
                SessionStatus.REPORTED,
                SessionStatus.COMPLETED,
            ]),
            SimulationSession.diucp.is_not(None),
        )
        # id como desempate: ver nota en sessions.py — la ventana de consistency
        # debe ser determinista también bajo empates de started_at.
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

    # 11. Noise metrics
    total_events_received = len(body.events)
    noise = compute_noise_metrics(
        session_id="",
        canonical_events=canonical_events,
        invalid_event_count=invalid_event_count,
        total_events_received=total_events_received,
    )

    # 12. Build DecisionTrace — runs the full scoring pipeline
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

    # 13. Extract DiucpResult and risk tier
    diucp_result = trace.axis_values
    risk_tier = tier_from_diucp(diucp_result.diucp, config=DEFAULT_CONFIG)

    # 14. Persist session — token_id set, user_id=NULL (CHECK constraint enforced)
    try:
        decision_path_enum = DecisionPath(resolved_path)
    except ValueError:
        decision_path_enum = DecisionPath.NONE

    session_record = SimulationSession(
        id=session_id,
        token_id=token.token,       # anonymous token identity
        user_id=None,               # privacy: no user linkage
        # Tenant tag para aislamiento multi-tenant. company_id NO identifica al
        # participante (es la empresa, no la persona) — no viola la privacidad
        # token-based. Sin esto, los endpoints de admin que filtran por
        # company_id (GET /sessions, reports, replay, bundle) aíslan contra una
        # columna siempre-NULL: control ilusorio y funcionalmente roto.
        company_id=assignment.company_id,
        case_id=case.case_id,
        case_hash=case.sha256,
        status=SessionStatus.SUBMITTED,
        decision_path=decision_path_enum,
        branch_ambiguity=branch_ambiguity,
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
    # Use a savepoint so IntegrityError rollback doesn't invalidate the session.
    try:
        async with db.begin_nested():
            db.add(session_record)
            await db.flush()

            # Canonical events → SessionEvent table
            for event in canonical_events:
                db.add(SessionEvent(
                    session_id=session_id,
                    event_type=event.event_type,
                    offset_ms=event.offset_ms,
                    payload=event.payload,
                ))

            # Audit log — all input events including dropped ones.
            # Hash chain por sesión: la cadena nace completa en esta transacción.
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

            # 15. Update token lifecycle — first_used_at (analytics marker).
            now = datetime.now(timezone.utc)
            if token.first_used_at is None:
                token.first_used_at = now

            # 16. Count completed cases (including this one, already flushed).
            completed_result = await db.execute(
                select(SimulationSession.case_id).distinct().where(
                    SimulationSession.token_id == token.token,
                    SimulationSession.status.in_([
                        SessionStatus.SCORED,
                        SessionStatus.REPORTED,
                        SessionStatus.COMPLETED,
                    ]),
                )
            )
            completed_case_ids = set(completed_result.scalars().all())
            cases_total = len(assignment.case_ids)
            cases_completed = len(completed_case_ids & set(assignment.case_ids))
            case_index = assignment.case_ids.index(body.case_id) + 1
            is_complete = cases_completed >= cases_total

            # 17. Mark token as completed if all cases done — same transaction.
            if is_complete and token.completed_at is None:
                token.completed_at = now

            # All inserts succeeded — transition SUBMITTED → SCORED.
            apply_transition(session_record, SessionStatus.SCORED)

    except IntegrityError:
        # UNIQUE(token_id, case_id) violated — concurrent race. Treat as replay.
        # Savepoint rolled back; outer session is still usable.
        existing_result = await db.execute(
            select(SimulationSession).where(
                SimulationSession.token_id == token.token,
                SimulationSession.case_id == body.case_id,
            )
        )
        existing = existing_result.scalar_one_or_none()
        if existing is None:
            raise HTTPException(status_code=409, detail="Conflict")
        completed_result = await db.execute(
            select(SimulationSession.case_id).distinct().where(
                SimulationSession.token_id == token.token,
                SimulationSession.status.in_([
                    SessionStatus.SCORED, SessionStatus.REPORTED, SessionStatus.COMPLETED,
                ]),
            )
        )
        completed_case_ids = set(completed_result.scalars().all())
        cases_total = len(assignment.case_ids)
        cases_completed = len(completed_case_ids & set(assignment.case_ids))
        case_index = assignment.case_ids.index(body.case_id) + 1
        return SimSessionResponse(
            status="ok",
            session_id=str(existing.id),
            case_id=existing.case_id,
            case_index=case_index,
            cases_total=cases_total,
            cases_completed=cases_completed,
            is_complete=cases_completed >= cases_total,
        )

    # Savepoint succeeded — commit the outer transaction.
    await db.commit()

    # Telemetría de negocio sin PII (company = tenant, nunca la persona).
    track("session.scored", company_id=assignment.company_id, properties={
        "flow": "token", "case_id": case.case_id, "is_complete": is_complete,
    })

    return SimSessionResponse(
        status="ok",
        session_id=str(session_id),
        case_id=case.case_id,
        case_index=case_index,
        cases_total=cases_total,
        cases_completed=cases_completed,
        is_complete=is_complete,
    )
