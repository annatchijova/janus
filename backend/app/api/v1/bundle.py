"""
GET /api/v1/sessions/{session_id}/bundle

Produces a sealed, self-contained reproducibility package for one session.
Designed to be exported and verified offline — no live system access required
after export.

WHAT THE BUNDLE CONTAINS
========================
  session:      identity, status, audit chain (trace_hash, config_hash, engine_version)
  events:       canonical event sequence (the exact scoring inputs)
  scoring:      full DecisionTrace.to_audit_dict() — axis values, telemetry, derived states
  explanation:  ExplanationTrace.to_dict() — deterministic per-event breakdown
  config_audit: DiucpConfigV1.to_audit_dict() — weight and threshold snapshot

BUNDLE HASH
===========
bundle_hash = SHA-256 of canonical JSON of:
  {bundle_version, session_id, case_id, case_hash, trace_hash, config_hash,
   engine_version, events, scoring}

The hash covers the content an auditor needs to independently verify the score.
It does NOT cover explanation (derived from inputs already in the hash) or
config_audit (covered by config_hash), or bundle metadata (bundle_id,
bundle_created_at — those change per export and should not affect the hash).

DIFFERENCE FROM /replay
=======================
  /replay: re-runs the pipeline and verifies is_deterministic (hash comparison)
  /bundle: packages the stored + derived audit data for offline export
           Returns the bundle regardless of hash match.
           Includes config_audit for cross-version parameter comparison.

STATE CONTRACT
==============
Requires session status in {SCORED, REPORTED, COMPLETED}.
Does NOT trigger state transitions (pure read).
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.case_adapter import JanusCase, load_cases_dir
from ...core.context_graph import parse_context_graph, ContextGraphSchemaError, ContextGraphVersionError
from ...core.decision_trace import DecisionTrace
from ...core.diucp_config import DEFAULT_CONFIG
from ...core.explanation_trace import build_explanation_trace
from ...core.scoring import EventRecord
from ...core.state_machine import require_status
from .clerk_auth import require_org_admin
from .session_case import resolve_session_case
from ...config import settings
from ...models.company import Company
from ...db import get_db
from ...models.session import SessionStatus, SimulationSession, SessionEvent
from .schemas import BundleEventRecord, BundleResponse, BundleSessionInfo

router = APIRouter(prefix="/sessions", tags=["sessions"])

BUNDLE_VERSION = "1.0.0"


# ---------------------------------------------------------------------------
# Dependency — case registry (same pattern as replay.py)
# ---------------------------------------------------------------------------

def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


# ---------------------------------------------------------------------------
# Bundle hash
# ---------------------------------------------------------------------------

def _compute_bundle_hash(
    *,
    session: SimulationSession,
    events: list[BundleEventRecord],
    scoring: dict,
) -> str:
    """
    SHA-256 of canonical bundle content.

    Covers: bundle_version, session identity + audit chain, events, scoring output.
    Deterministic: same stored data → same hash.
    """
    canonical = {
        "bundle_version": BUNDLE_VERSION,
        "session_id": str(session.id),
        "case_id": session.case_id,
        "case_hash": session.case_hash or "",
        "trace_hash": session.trace_hash or "",
        "config_hash": getattr(session, "config_hash", None) or "",
        "engine_version": session.engine_version or "",
        "events": [
            {
                "event_type": ev.event_type,
                "offset_ms": ev.offset_ms,
                "payload": ev.payload,
            }
            for ev in events
        ],
        "scoring": scoring,
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.get("/{session_id}/bundle", response_model=BundleResponse)
async def get_session_bundle(
    session_id: str,
    company: Company = Depends(require_org_admin),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> BundleResponse:
    """
    Return the sealed reproducibility bundle for a scored session.

    The bundle_hash covers session identity, events, and scoring output.
    Use it to verify the bundle has not been tampered with after export.

    config_audit reflects the CURRENT engine configuration. Compare
    config_audit.config_hash against session.config_hash to detect
    parameter drift since the original session was scored.
    """
    # 1. Parse session_id
    try:
        sid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid session_id: '{session_id}'")

    # 2. Load session
    result = await db.execute(
        select(SimulationSession)
        .where(SimulationSession.id == sid)
        .where(SimulationSession.company_id == company.id)
    )
    session: SimulationSession | None = result.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")

    # 3. State guard — bundle requires scored session
    require_status(
        session,
        {SessionStatus.SCORED, SessionStatus.REPORTED, SessionStatus.COMPLETED},
        operation="bundle export",
    )

    # 4. Load canonical events
    events_result = await db.execute(
        select(SessionEvent)
        .where(SessionEvent.session_id == sid)
        .order_by(SessionEvent.offset_ms)
    )
    db_events = events_result.scalars().all()

    event_records: list[EventRecord] = [
        EventRecord(
            event_type=ev.event_type,
            offset_ms=ev.offset_ms,
            payload=ev.payload or {},
        )
        for ev in db_events
    ]

    bundle_events = [
        BundleEventRecord(
            event_type=ev.event_type.value,
            offset_ms=ev.offset_ms,
            payload=ev.payload or {},
        )
        for ev in db_events
    ]

    # 5. Load case and rebuild DecisionTrace (required for scoring dict + explanation)
    case = cases.get(session.case_id)
    if case is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Case '{session.case_id}' for session '{session_id}' not found in registry. "
                "Bundle export requires the case to still be available."
            ),
        )

    case = resolve_session_case(session, case)

    try:
        context_graph = parse_context_graph(case.context_graph_raw)
    except (ContextGraphSchemaError, ContextGraphVersionError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Case '{session.case_id}' context_graph invalid: {exc}",
        )

    final_decision = (
        session.decision_path.value
        if hasattr(session.decision_path, "value")
        else str(session.decision_path or "NONE")
    )

    # Rebuild with stored engine_version (same as replay — cross-version audit integrity)
    trace = DecisionTrace.build(
        session_id=sid,
        case_id=session.case_id,
        case_hash=session.case_hash or "",
        events=event_records,
        decision_path=final_decision,
        case_branches=case.to_scoring_branches(),
        context_graph=context_graph,
        prior_consistency=(
            Decimal(str(session.behavioral_consistency))
            if session.behavioral_consistency is not None else None
        ),
        engine_version=session.engine_version or "",
    )

    scoring_dict = trace.to_audit_dict()

    # 6. Build explanation trace (deterministic, no LLM)
    explanation_trace = build_explanation_trace(trace, context_graph)

    # 7. Compute bundle hash (covers identity + events + scoring)
    bundle_hash = _compute_bundle_hash(
        session=session,
        events=bundle_events,
        scoring=scoring_dict,
    )

    # 8. Assemble bundle
    session_info = BundleSessionInfo(
        session_id=str(session.id),
        case_id=session.case_id,
        case_hash=session.case_hash or "",
        status=session.status.value,
        decision_path=final_decision,
        started_at=session.started_at.isoformat() if session.started_at else "",
        completed_at=session.completed_at.isoformat() if session.completed_at else None,
        engine_version=session.engine_version,
        trace_hash=session.trace_hash,
        config_hash=getattr(session, "config_hash", None),
    )

    return BundleResponse(
        bundle_id=str(uuid.uuid4()),
        bundle_version=BUNDLE_VERSION,
        bundle_created_at=datetime.now(timezone.utc).isoformat(),
        bundle_hash=bundle_hash,
        session=session_info,
        events=bundle_events,
        scoring=scoring_dict,
        explanation=explanation_trace.to_dict(),
        config_audit=DEFAULT_CONFIG.to_audit_dict(),
    )
