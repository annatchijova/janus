"""
DecisionTrace — the immutable, versioned audit object for one simulation session.

IMMUTABILITY INVARIANT:
    A DecisionTrace is never modified after construction.
    Replaying with a different engine version produces a NEW DecisionTrace
    (with trace_version > 1 and parent_trace_id set), not a mutation.

    Enforced by:
      - events stored as tuple[EventRecord, ...] (not list)
      - derived_states stored as tuple[DerivedState, ...]
      - trace_hash computed in __post_init__ covers all inputs
      - build() is the only constructor (no direct __init__ calls)

VERSION FIELD:
    trace_version: int — starts at 1. Replay increments this.
    engine_version: str — DIUCP spec version used for this trace.
    parent_trace_id: uuid | None — set on replayed traces, None on original.

AUDIT CHAIN:
    trace_hash covers: events + case_hash + context_graph_version +
                       final_decision + engine_version
    Any modification to any of these breaks the hash.
    parent_trace_id is NOT in the hash (it's metadata, not computed content).

Captures the full computation chain:
    raw_events (optional) → events[] → derived_states[] →
    axis_values (DiucpResult) → final_decision → trace_hash
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field, asdict
from typing import Sequence

from .context_graph import ContextGraph
from .diucp_config import DiucpConfigV1
from .schema_version import DIUCP_SPEC_VERSION, DECISION_TRACE_VERSION
from .scoring import (
    EventRecord,
    DiucpResult,
    score_session,
    EventType,
)


# ---------------------------------------------------------------------------
# DerivedState — incremental axis snapshot
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DerivedState:
    """
    Snapshot of computed state after processing events[0..after_event_idx].

    Incremental: one entry per event. Captures how axes evolved during the
    session, not just the final value.
    """
    after_event_idx: int        # 0-based index into DecisionTrace.events
    event_type: str             # EventType.value string (for serialization)
    offset_ms: int

    # Axis 1 — max verification level reached so far (0–4)
    verification_depth: int

    # Derived telemetry accumulated so far
    channel_switch_count: int
    context_retrievals: int
    hesitation_count: int
    decoy_interaction: bool

    # Whether any verification event has occurred at all
    any_verification: bool

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# DecisionTrace
# ---------------------------------------------------------------------------

@dataclass
class DecisionTrace:
    """
    Immutable audit object for one simulation session.

    NEVER construct directly. Use DecisionTrace.build() or Replay.execute().

    Immutability contract:
      - events and derived_states are tuples (not lists)
      - trace_hash is computed in __post_init__ and covers all input fields
      - trace_version / parent_trace_id track the replay chain
      - No field should be reassigned after construction

    Note: @dataclass without frozen=True is used because DiucpResult contains
    Decimal fields that are not hashable. The immutability contract is enforced
    structurally (tuples + hash coverage + build() factory), not by frozen=True.
    """
    # --- Identity ---
    session_id: uuid.UUID
    case_id: str
    case_hash: str
    context_graph_version: str

    # --- Event sequence (tuples — immutable) ---
    events: tuple[EventRecord, ...]
    derived_states: tuple[DerivedState, ...]

    # --- Scoring output ---
    axis_values: DiucpResult
    final_decision: str   # DecisionPath.value

    # --- Version chain ---
    engine_version: str = field(default=DIUCP_SPEC_VERSION)
    trace_schema_version: str = field(default=DECISION_TRACE_VERSION)
    trace_version: int = field(default=1)
    parent_trace_id: uuid.UUID | None = field(default=None)

    # --- Config fingerprint (separate audit dimension from trace_hash) ---
    # Covers: weights, risk thresholds, noise model, config_version.
    # NOT included in trace_hash — weight changes don't invalidate historical traces.
    # A config_hash mismatch during replay means parameters changed between runs.
    config_hash: str | None = field(default=None)

    # --- Tamper-evident hash (computed, not provided) ---
    trace_hash: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "trace_hash", self._compute_hash())

    def _compute_hash(self) -> str:
        """
        SHA-256 over the canonical representation.

        Covers: case_id, case_hash, context_graph_version, final_decision,
                engine_version, and the full event sequence (type + offset + payload).

        NOT covered: session_id, trace_version, parent_trace_id —
        these are metadata, not computed content. Two replays of the same
        events with the same engine produce the same hash.
        """
        canonical = {
            "case_id": self.case_id,
            "case_hash": self.case_hash,
            "context_graph_version": self.context_graph_version,
            "final_decision": self.final_decision,
            "engine_version": self.engine_version,
            "events": [
                {
                    "type": e.event_type.value,
                    "offset_ms": e.offset_ms,
                    "payload": e.payload,
                }
                for e in self.events
            ],
        }
        return hashlib.sha256(
            json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()

    # ------------------------------------------------------------------
    # Builder (primary constructor)
    # ------------------------------------------------------------------

    @classmethod
    def build(
        cls,
        *,
        session_id: uuid.UUID,
        case_id: str,
        case_hash: str,
        events: Sequence[EventRecord],
        decision_path: str,
        case_branches: dict,
        context_graph: ContextGraph,
        prior_consistency=None,
        engine_version: str = DIUCP_SPEC_VERSION,
        trace_version: int = 1,
        parent_trace_id: uuid.UUID | None = None,
        config: DiucpConfigV1 | None = None,
    ) -> "DecisionTrace":
        """
        Build a DecisionTrace from canonical events.

        Steps:
          1. Compute derived_states incrementally over the event sequence.
          2. Call score_session() to get the final DiucpResult.
          3. Store everything as tuples.
          4. Compute trace_hash in __post_init__.

        config: optional DiucpConfigV1 — when provided, scoring uses its weights
            instead of module-level defaults, and config.config_hash is stored on
            the trace. This is the preferred call pattern for new sessions.
            Replay callers typically omit config (historical traces have no config_hash).

        For replay with new engine: pass engine_version, trace_version > 1,
        and parent_trace_id. The new trace will have a different hash if
        engine_version changed (even with identical events).
        """
        events_tuple = tuple(events)
        derived_states_tuple = tuple(_build_derived_states(list(events_tuple)))

        axis_values = score_session(
            events=list(events_tuple),
            decision_path=decision_path,
            case_branches=case_branches,
            context_graph=context_graph.model_dump(),
            prior_consistency=prior_consistency,
            weight_set=config.weights if config is not None else None,
        )

        return cls(
            session_id=session_id,
            case_id=case_id,
            case_hash=case_hash,
            context_graph_version=context_graph.version,
            events=events_tuple,
            derived_states=derived_states_tuple,
            axis_values=axis_values,
            final_decision=decision_path,
            engine_version=engine_version,
            trace_version=trace_version,
            parent_trace_id=parent_trace_id,
            config_hash=config.config_hash if config is not None else None,
        )

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def event_at(self, idx: int) -> EventRecord:
        return self.events[idx]

    def state_at(self, idx: int) -> DerivedState:
        """State snapshot after processing events[idx]."""
        return self.derived_states[idx]

    def first_event_of_type(self, event_type: EventType) -> EventRecord | None:
        return next((e for e in self.events if e.event_type == event_type), None)

    def events_of_type(self, event_type: EventType) -> list[EventRecord]:
        return [e for e in self.events if e.event_type == event_type]

    def verification_first_reached_at(self, depth: int) -> DerivedState | None:
        """
        DerivedState where verification_depth first reached `depth`.
        Example use: "At event #4 (CHANNEL_SWITCH), verification reached Level 3."
        """
        for ds in self.derived_states:
            if ds.verification_depth >= depth:
                return ds
        return None

    @property
    def is_replay(self) -> bool:
        return self.trace_version > 1

    def to_audit_dict(self) -> dict:
        """
        Serializable representation for audit log / sealed bundle.
        All Decimal values are strings to preserve precision. No floats.
        """
        av = self.axis_values
        return {
            "session_id": str(self.session_id),
            "case_id": self.case_id,
            "case_hash": self.case_hash,
            "context_graph_version": self.context_graph_version,
            "final_decision": self.final_decision,
            "trace_hash": self.trace_hash,
            "config_hash": self.config_hash,
            "engine_version": self.engine_version,
            "trace_schema_version": self.trace_schema_version,
            "trace_version": self.trace_version,
            "parent_trace_id": (
                str(self.parent_trace_id) if self.parent_trace_id else None
            ),
            "axis_values": {
                "verification_depth": av.verification_depth,
                "action_safety": av.action_safety,
                "context_sensitivity": str(av.context_sensitivity),
                "behavioral_consistency": (
                    str(av.behavioral_consistency)
                    if av.behavioral_consistency is not None else None
                ),
                "silent_system_failure": av.silent_system_failure,
                "diucp": str(av.diucp),
                "behavioral_profile": av.behavioral_profile.value,
            },
            "telemetry": {
                "path_entropy": str(av.path_entropy),
                "hesitation_count": av.hesitation_count,
                "channel_switch_count": av.channel_switch_count,
                "context_retrievals": av.context_retrievals,
                "decoy_interaction": av.decoy_interaction,
                "time_to_first_action_ms": av.time_to_first_action_ms,
                "time_to_decision_ms": av.time_to_decision_ms,
            },
            "event_count": len(self.events),
            "derived_states": [ds.to_dict() for ds in self.derived_states],
        }


# ---------------------------------------------------------------------------
# Internal: incremental derived state computation
# ---------------------------------------------------------------------------

_VERIFICATION_EVENTS_LEVELS: dict[EventType, int] = {
    EventType.HOVER_LINK:        1,
    EventType.HOVER_SENDER:      1,
    EventType.HOVER_ATTACHMENT:  1,
    EventType.INSPECT_HEADERS:   2,
    EventType.CONTEXT_RETRIEVAL: 2,
    EventType.OPEN_TICKET:       2,
    EventType.CHANNEL_SWITCH:    3,
    EventType.VERIFY_EXTERNAL:   3,
}

_ANY_VERIFICATION_TYPES: frozenset[EventType] = frozenset({
    EventType.HOVER_LINK,
    EventType.HOVER_SENDER,
    EventType.HOVER_ATTACHMENT,
    EventType.INSPECT_HEADERS,
    EventType.CONTEXT_RETRIEVAL,
    EventType.CHANNEL_SWITCH,
    EventType.VERIFY_EXTERNAL,
    EventType.OPEN_TICKET,
})


def _build_derived_states(events: list[EventRecord]) -> list[DerivedState]:
    """
    Compute a DerivedState snapshot after each event. O(n), no re-scanning.
    """
    states: list[DerivedState] = []

    verification_depth = 0
    channel_switch_count = 0
    context_retrievals = 0
    decoy_interaction = False
    any_verification = False
    hover_targets: set[str] = set()
    hesitation_count = 0

    for idx, event in enumerate(events):
        et = event.event_type

        if et == EventType.VERIFY_EXTERNAL and event.payload.get("voice"):
            verification_depth = max(verification_depth, 4)
        elif et in _VERIFICATION_EVENTS_LEVELS:
            verification_depth = max(
                verification_depth, _VERIFICATION_EVENTS_LEVELS[et]
            )

        if et in _ANY_VERIFICATION_TYPES:
            any_verification = True

        if et == EventType.CHANNEL_SWITCH:
            channel_switch_count += 1

        if et == EventType.CONTEXT_RETRIEVAL:
            context_retrievals += 1

        if et == EventType.DECOY_INTERACTION:
            decoy_interaction = True

        target = event.payload.get("target", "")
        if target and et in (
            EventType.HOVER_LINK, EventType.HOVER_SENDER, EventType.HOVER_ATTACHMENT
        ):
            if target in hover_targets:
                hesitation_count += 1
            hover_targets.add(target)

        states.append(DerivedState(
            after_event_idx=idx,
            event_type=et.value,
            offset_ms=event.offset_ms,
            verification_depth=verification_depth,
            channel_switch_count=channel_switch_count,
            context_retrievals=context_retrievals,
            hesitation_count=hesitation_count,
            decoy_interaction=decoy_interaction,
            any_verification=any_verification,
        ))

    return states
