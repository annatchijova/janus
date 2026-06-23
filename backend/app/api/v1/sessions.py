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

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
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

class _EventPassthrough:
    """Sentinel: EventRecord that bypasses the normalizer."""
    def __init__(self, event_type: EventType, offset_ms: int, payload: dict):
        self.event_type = event_type
        self.offset_ms = offset_ms
        self.payload = payload


def _to_raw_event(event_in: RawEventIn) -> RawEvent | _EventPassthrough | None:
    """
    Convert API input to RawEvent for the normalizer.

    Accepts both RawEventType strings (canonical normalizer input) and
    EventType strings (canonical scoring input — passed through directly
    via a synthetic RawEvent if the normalizer can't resolve them).
    Returns None if the raw_type is unrecognized.
    """
    try:
        raw_type = RawEventType(event_in.raw_type)
        return RawEvent(raw_type=raw_type, offset_ms=event_in.offset_ms, payload=event_in.payload)
    except ValueError:
        # raw_type not in RawEventType — check if it's a canonical EventType string
        # passed directly by the client (allowed for backward compatibility)
        try:
            event_type = EventType(event_in.raw_type)
            return _EventPassthrough(event_type=event_type, offset_ms=event_in.offset_ms, payload=event_in.payload)
        except ValueError:
            return None   # unknown type


def _normalize_events(
    events_in: list[RawEventIn],
    strict: bool = False,
) -> tuple[list[EventRecord], int]:
    """
    Convert API event list to canonical EventRecord list.

    Returns:
        (canonical_events, invalid_event_count)

    Two paths:
    1. RawEventType → RawEvent → normalize_batch() → EventRecord
    2. EventType (passthrough) → EventRecord directly

    If strict=True and any event is unrecognized, raises HTTPException 422.
    If strict=False, unrecognized events are dropped and counted.
    """
    raw_events: list[RawEvent] = []
    passthrough: list[tuple[int, _EventPassthrough]] = []  # (original_index, event)
    invalid_count = 0
    unknown_types: list[str] = []

    for i, ev_in in enumerate(events_in):
        converted = _to_raw_event(ev_in)
        if converted is None:
            invalid_count += 1
            unknown_types.append(ev_in.raw_type)
            continue
        if isinstance(converted, _EventPassthrough):
            passthrough.append((i, converted))
        else:
            raw_events.append(converted)

    if strict and invalid_count > 0:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unknown event type(s) in strict mode: {unknown_types}. "
                "Set JANUS_EVENT_VALIDATION_MODE=soft to drop unknown events silently."
            ),
        )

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
    return all_records, invalid_count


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

    Idempotency-Key header: if provided, a second request with the same key
    and user_id replays the original response without re-scoring.

    Event validation: controlled by JANUS_EVENT_VALIDATION_MODE.
    - soft (default): unknown event types dropped, counted in invalid_event_count.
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

    # 4. Parse and validate context_graph (ContextGraph Pydantic model required by trace builder)
    try:
        context_graph = parse_context_graph(case.context_graph_raw)
    except (ContextGraphSchemaError, ContextGraphVersionError) as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Case '{request.case_id}' has an invalid context_graph: {exc}",
        )

    # 5. Normalize event stream (Raw → Canonical)
    strict_mode = settings.event_validation_mode == "strict"
    canonical_events, invalid_event_count = _normalize_events(request.events, strict=strict_mode)

    # 6. Build case_branches in scoring format
    case_branches = case.to_scoring_branches()

    # 7. Parse prior_consistency
    prior_consistency: Decimal | None = None
    if request.prior_consistency is not None:
        try:
            prior_consistency = Decimal(request.prior_consistency)
        except Exception:
            raise HTTPException(
                status_code=422,
                detail=f"prior_consistency '{request.prior_consistency}' is not a valid Decimal.",
            )

    # 8. Build DecisionTrace — calls score_session() internally.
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

    # 11. Persist to DB — state machine: CREATED → SUBMITTED → SCORED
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

    for event in canonical_events:
        db.add(SessionEvent(
            session_id=session_id,
            event_type=event.event_type,
            offset_ms=event.offset_ms,
            payload=event.payload,
        ))

    await db.commit()

    # 12. Build response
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
        invalid_event_count=invalid_event_count,
    )


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False
