"""
POST /api/v1/sessions

Executes the full deterministic pipeline:
  Raw Events → EventNormalizer → ContextGraph → Scoring Engine → DecisionTrace → Persist

Pipeline contract:
1. Determinism: same (case_id, decision_path, events, prior_consistency) → same trace_hash.
2. No enrichment: the API does not infer, interpolate, or patch the event stream.
3. Decision final = event stream: decision_path is validated against case branches,
   then passed unchanged into the scoring engine.
4. No floats: all Decimal fields serialized as strings.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.case_adapter import JanusCase, load_cases_dir
from ...core.context_graph import parse_context_graph, ContextGraphSchemaError, ContextGraphVersionError
from ...core.decision_trace import DecisionTrace
from ...core.event_normalizer import RawEvent, RawEventType, normalize_batch
from ...core.risk_tier import tier_from_diucp
from ...core.scoring import EventRecord
from ...db import get_db
from ...models.session import DecisionPath, SessionStatus, SimulationSession, SessionEvent, EventType
from .schemas import DiucpAxes, RawEventIn, SessionCreateRequest, SessionCreateResponse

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
# Internal helpers
# ---------------------------------------------------------------------------

def _to_raw_event(event_in: RawEventIn) -> RawEvent | None:
    """
    Convert API input to RawEvent for the normalizer.

    Accepts both RawEventType strings (canonical normalizer input) and
    EventType strings (canonical scoring input — passed through directly
    via a synthetic RawEvent if the normalizer can't resolve them).
    Returns None if the raw_type is unrecognized (dropped silently per
    normalization contract — unknown types are not scoring errors).
    """
    try:
        raw_type = RawEventType(event_in.raw_type)
        return RawEvent(raw_type=raw_type, offset_ms=event_in.offset_ms, payload=event_in.payload)
    except ValueError:
        # raw_type not in RawEventType — check if it's a canonical EventType string
        # passed directly by the client (allowed for backward compatibility)
        try:
            event_type = EventType(event_in.raw_type)
            # Wrap as EventRecord directly — bypass normalizer
            return _EventPassthrough(event_type=event_type, offset_ms=event_in.offset_ms, payload=event_in.payload)
        except ValueError:
            return None   # unknown type — drop silently


class _EventPassthrough:
    """Sentinel: EventRecord that bypasses the normalizer."""
    def __init__(self, event_type: EventType, offset_ms: int, payload: dict):
        self.event_type = event_type
        self.offset_ms = offset_ms
        self.payload = payload


def _normalize_events(events_in: list[RawEventIn]) -> list[EventRecord]:
    """
    Convert API event list to canonical EventRecord list.

    Two paths:
    1. RawEventType → RawEvent → normalize_batch() → EventRecord
    2. EventType (passthrough) → EventRecord directly
    """
    raw_events: list[RawEvent] = []
    passthrough: list[tuple[int, _EventPassthrough]] = []  # (original_index, event)

    for i, ev_in in enumerate(events_in):
        converted = _to_raw_event(ev_in)
        if converted is None:
            continue
        if isinstance(converted, _EventPassthrough):
            passthrough.append((i, converted))
        else:
            raw_events.append(converted)

    # Normalize the RawEvent batch
    canonical_from_normalizer = normalize_batch(raw_events)

    # Merge passthrough events (preserving offset order)
    passthrough_records = [
        EventRecord(event_type=pt.event_type, offset_ms=pt.offset_ms, payload=pt.payload)
        for _, pt in passthrough
    ]

    # Sort all canonical events by offset_ms to preserve temporal order
    all_records = canonical_from_normalizer + passthrough_records
    all_records.sort(key=lambda e: e.offset_ms)
    return all_records


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.post("", response_model=SessionCreateResponse, status_code=201)
async def create_session(
    request: SessionCreateRequest,
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> SessionCreateResponse:
    """
    Execute the full simulation pipeline for one participant session.

    The trace_hash in the response is deterministic: calling this endpoint
    twice with identical inputs produces the same hash. Use it to verify
    replay integrity.
    """
    # 1. Resolve case
    case = cases.get(request.case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Case '{request.case_id}' not found.")

    # 2. Validate decision_path against case branches
    if request.decision_path not in case.decision_tree and request.decision_path != "NONE":
        valid_paths = sorted(case.decision_tree.keys()) + ["NONE"]
        raise HTTPException(
            status_code=422,
            detail=f"decision_path '{request.decision_path}' is not a valid branch for case "
                   f"'{request.case_id}'. Valid: {valid_paths}",
        )

    # 3. Parse and validate context_graph (ContextGraph Pydantic model required by trace builder)
    try:
        context_graph = parse_context_graph(case.context_graph_raw)
    except (ContextGraphSchemaError, ContextGraphVersionError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Case '{request.case_id}' has an invalid context_graph: {exc}",
        )

    # 4. Normalize event stream (Raw → Canonical)
    canonical_events = _normalize_events(request.events)

    # 5. Build case_branches in scoring format
    case_branches = case.to_scoring_branches()

    # 6. Parse prior_consistency
    prior_consistency: Decimal | None = None
    if request.prior_consistency is not None:
        try:
            prior_consistency = Decimal(request.prior_consistency)
        except Exception:
            raise HTTPException(
                status_code=422,
                detail=f"prior_consistency '{request.prior_consistency}' is not a valid Decimal.",
            )

    # 7 + 8. Build DecisionTrace — calls score_session() internally.
    # Do NOT call score_session() separately; trace.axis_values IS the DiucpResult.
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

    # 9. Extract DiucpResult from trace (trace.build() already scored internally)
    diucp_result = trace.axis_values

    # 10. Determine risk tier
    risk_tier = tier_from_diucp(diucp_result.diucp)

    # 11. Persist to DB
    try:
        decision_path_enum = DecisionPath(request.decision_path)
    except ValueError:
        decision_path_enum = DecisionPath.NONE

    session_record = SimulationSession(
        id=session_id,
        user_id=uuid.UUID(request.user_id) if _is_uuid(request.user_id) else None,
        case_id=case.case_id,
        case_hash=case.sha256,
        status=SessionStatus.COMPLETED,
        decision_path=decision_path_enum,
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

    for event in canonical_events:
        db.add(SessionEvent(
            session_id=session_id,
            event_type=event.event_type,
            offset_ms=event.offset_ms,
            payload=event.payload,
        ))

    await db.commit()

    # 11. Build response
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

    return SessionCreateResponse(
        session_id=str(session_id),
        case_id=case.case_id,
        diucp=diucp_response,
        behavioral_profile=diucp_result.behavioral_profile.value,
        risk_tier=risk_tier.value,
        trace_hash=trace.trace_hash,
        engine_version=trace.engine_version,
    )


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False
