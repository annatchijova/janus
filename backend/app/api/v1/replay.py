"""
POST /api/v1/sessions/{session_id}/replay

Reconstructs the full DIUCP scoring pipeline from stored canonical events and
verifies that the result is bit-for-bit identical to the original.

Forensic contract:
  "Same inputs + same engine → same trace_hash. Always."

This endpoint is the external proof of determinism. It:
  1. Reads the stored SimulationSession and its canonical SessionEvent records.
  2. Reads the case (for context_graph and case_branches — must still be in registry).
  3. Calls DecisionTrace.build() with the exact same inputs as the original session.
  4. Compares the new trace_hash to the stored trace_hash.
  5. Returns the full audit dict and structured ExplanationTrace.

hash_verification.matches=True means: this session can be reproduced exactly
from the stored data. hash_verification.matches=False means: something in the
reconstruction differs from the original (engine version change, case mutation,
or data corruption). Either way, the full trace is returned for inspection.

Note: Replay uses the engine version stored in the session, not the current
engine default. This ensures cross-version audit integrity.
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pathlib import Path

from ...core.case_adapter import JanusCase, load_cases_dir
from ...core.context_graph import parse_context_graph, ContextGraphSchemaError, ContextGraphVersionError
from ...core.decision_trace import DecisionTrace
from ...core.diucp_config import DEFAULT_CONFIG
from ...core.explanation_trace import build_explanation_trace
from ...core.scoring import EventRecord
from ...core.state_machine import require_status
from .clerk_auth import require_org_admin
from .session_case import resolve_session_case
from ...db import get_db
from ...models.company import Company
from ...models.session import SessionStatus, SimulationSession, SessionEvent, BehavioralProfile
from ...config import settings
from .schemas import ConfigVerification, HashVerification, ReplayResponse

router = APIRouter(prefix="/sessions", tags=["sessions"])


# ---------------------------------------------------------------------------
# Dependency — case registry (same as sessions.py and reports.py)
# ---------------------------------------------------------------------------

def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.post("/{session_id}/replay", response_model=ReplayResponse)
async def replay_session(
    session_id: str,
    company: Company = Depends(require_org_admin),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> ReplayResponse:
    """
    Reconstruct and verify the scoring pipeline for an existing session.

    Returns the full DecisionTrace audit dict and structured ExplanationTrace.
    hash_verification.matches=True confirms full determinism.
    """
    # 1. Parse session_id
    try:
        sid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid session_id: '{session_id}'")

    # 2. Load session from DB
    result = await db.execute(
        select(SimulationSession)
        .where(SimulationSession.id == sid)
        .where(SimulationSession.company_id == company.id)
    )
    session: SimulationSession | None = result.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")

    # 2b. State machine guard — replay requires SCORED or REPORTED
    require_status(
        session,
        {SessionStatus.SCORED, SessionStatus.REPORTED, SessionStatus.COMPLETED},
        operation="replay",
    )

    # 3. Load canonical events from DB (these are the stored scoring inputs)
    events_result = await db.execute(
        select(SessionEvent)
        .where(SessionEvent.session_id == sid)
        .order_by(SessionEvent.offset_ms)
    )
    db_events = events_result.scalars().all()
    events: list[EventRecord] = [
        EventRecord(
            event_type=ev.event_type,
            offset_ms=ev.offset_ms,
            payload=ev.payload or {},
        )
        for ev in db_events
    ]

    # 4. Load case
    case = cases.get(session.case_id)
    if case is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Case '{session.case_id}' for session '{session_id}' not found in registry. "
                "Replay requires the case to still be available."
            ),
        )

    case = resolve_session_case(session, case)

    # 5. Parse context_graph
    try:
        context_graph = parse_context_graph(case.context_graph_raw)
    except (ContextGraphSchemaError, ContextGraphVersionError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Case '{session.case_id}' context_graph invalid: {exc}",
        )

    # 6. Reconstruct DecisionTrace with the same engine_version as the original
    # Use stored engine_version to ensure cross-version audit integrity.
    # Note: if the engine version is different, the hash will differ — this is
    # intentional and expected. The hash_verification.matches=False tells the caller.
    final_decision = (
        session.decision_path.value
        if hasattr(session.decision_path, "value")
        else str(session.decision_path or "NONE")
    )

    replay_trace = DecisionTrace.build(
        session_id=sid,
        case_id=session.case_id,
        case_hash=session.case_hash or "",
        events=events,
        decision_path=final_decision,
        case_branches=case.to_scoring_branches(),
        context_graph=context_graph,
        prior_consistency=(
            Decimal(str(session.behavioral_consistency))
            if session.behavioral_consistency is not None else None
        ),
        engine_version=session.engine_version or "",
        trace_version=(session.trace_version or 1) + 1,  # replay increments version
        parent_trace_id=sid,
    )

    # 7. Hash verification
    stored_hash = session.trace_hash or ""
    computed_hash = replay_trace.trace_hash
    matches = stored_hash == computed_hash

    # 8. Config verification (separate audit dimension from trace_hash)
    stored_config_hash: str | None = getattr(session, "config_hash", None)
    current_config_hash = DEFAULT_CONFIG.config_hash
    if stored_config_hash is None:
        config_matches = None   # legacy session — no config_hash stored
    else:
        config_matches = stored_config_hash == current_config_hash

    config_verification = ConfigVerification(
        stored_config_hash=stored_config_hash,
        current_config_hash=current_config_hash,
        matches=config_matches,
    )

    # 9. Build structured explanation trace
    explanation_trace = build_explanation_trace(replay_trace, context_graph)

    hash_verification = HashVerification(
        expected_hash=stored_hash,
        computed_hash=computed_hash,
        matches=matches,
    )

    return ReplayResponse(
        session_id=session_id,
        original_trace_hash=stored_hash,
        hash_verification=hash_verification,
        config_verification=config_verification,
        is_deterministic=matches,
        replay_engine_version=replay_trace.engine_version,
        trace=replay_trace.to_audit_dict(),
        explanation_trace=explanation_trace.to_dict(),
    )
