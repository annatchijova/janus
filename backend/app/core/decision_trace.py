"""
DecisionTrace — the complete, hashable audit object for one simulation session.

A DecisionTrace captures the full computation chain:
    events[] → derived_states[] → axis_values → final_decision

It is:
  1. Reproducible: given the same events + context_graph, the trace is always identical.
  2. Tamper-evident: trace_hash = SHA-256 over canonical (events + case_hash + decision).
     Any modification to any event or the final decision breaks the hash.
  3. Self-contained: explanation layer and report generator need only the trace.
     No database queries, no LLM calls.

The derived_states list is an incremental snapshot — one entry per event.
This lets the explanation layer say "at event #4 (CHANNEL_SWITCH), verification
depth reached Level 3" rather than only reporting the final state.

Usage:
    trace = DecisionTrace.build(
        session_id=...,
        case_id="JAN-005",
        case_hash="2ed9cc5a...",
        events=[EventRecord(...)],
        decision_path="D",
        case_branches={...},
        context_graph=parsed_cg,
        prior_consistency=None,
    )
    # trace.trace_hash is deterministic
    # trace.axis_values is a DiucpResult
    # trace.derived_states[i] shows state after event i
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field, asdict
from typing import Sequence

from .context_graph import ContextGraph
from .scoring import (
    EventRecord,
    DiucpResult,
    score_session,
    _compute_verification_depth,
    _compute_hesitation_count,
    EventType,
)


# ---------------------------------------------------------------------------
# DerivedState — incremental axis snapshot
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DerivedState:
    """
    Snapshot of computed state after processing events[0..after_event_idx].

    This captures how axes evolved during the session, not just the final value.
    Each DerivedState corresponds to one event in the events list.
    """
    after_event_idx: int        # 0-based index into DecisionTrace.events
    event_type: str             # EventType.value string (for serialization)
    offset_ms: int

    # Axis 1 — max verification level reached so far
    verification_depth: int

    # Derived telemetry accumulated so far
    channel_switch_count: int
    context_retrievals: int
    hesitation_count: int
    decoy_interaction: bool

    # Whether a verification event has occurred at all yet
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

    Build via DecisionTrace.build() — never construct directly.
    The trace_hash field is computed in __post_init__ and must not be set manually.
    """
    session_id: uuid.UUID
    case_id: str
    case_hash: str
    context_graph_version: str

    events: list[EventRecord]
    derived_states: list[DerivedState]
    axis_values: DiucpResult
    final_decision: str   # DecisionPath.value

    # SHA-256 over canonical (events + case_hash + context_graph_version + decision)
    # Computed in __post_init__. Tamper-evident.
    trace_hash: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "trace_hash", self._compute_hash())

    def _compute_hash(self) -> str:
        canonical = {
            "case_id": self.case_id,
            "case_hash": self.case_hash,
            "context_graph_version": self.context_graph_version,
            "final_decision": self.final_decision,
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
    # Builder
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
    ) -> "DecisionTrace":
        """
        Build a DecisionTrace from raw session inputs.

        This is the only constructor. It:
          1. Computes derived_states incrementally over the event sequence.
          2. Calls score_session() to get the final DiucpResult.
          3. Computes the trace_hash for tamper evidence.

        Args:
            session_id: UUID of the simulation session.
            case_id: e.g. "JAN-005"
            case_hash: SHA-256 from the case JSON (chain of custody).
            events: Ordered event sequence. Must be sorted by offset_ms.
            decision_path: Final branch chosen ("A"..."G" or "NONE").
            case_branches: decision_tree dict from the case JSON.
            context_graph: Validated ContextGraph object.
            prior_consistency: Decimal | None — behavioral consistency from prior sessions.

        Returns:
            DecisionTrace with all fields populated and trace_hash computed.
        """
        events_list = list(events)
        derived_states = _build_derived_states(events_list)

        axis_values = score_session(
            events=events_list,
            decision_path=decision_path,
            case_branches=case_branches,
            context_graph=context_graph.model_dump(),
            prior_consistency=prior_consistency,
        )

        return cls(
            session_id=session_id,
            case_id=case_id,
            case_hash=case_hash,
            context_graph_version=context_graph.version,
            events=events_list,
            derived_states=derived_states,
            axis_values=axis_values,
            final_decision=decision_path,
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
        Returns the DerivedState where verification_depth first reached `depth`.
        Useful for explanations: "You reached verification level 3 at event #4."
        """
        for ds in self.derived_states:
            if ds.verification_depth >= depth:
                return ds
        return None

    def to_audit_dict(self) -> dict:
        """
        Serializable representation of the trace for audit log / sealed bundle.
        All Decimal values converted to string to preserve precision.
        """
        av = self.axis_values
        return {
            "session_id": str(self.session_id),
            "case_id": self.case_id,
            "case_hash": self.case_hash,
            "context_graph_version": self.context_graph_version,
            "final_decision": self.final_decision,
            "trace_hash": self.trace_hash,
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
    Compute a DerivedState snapshot after each event, incrementally.

    This is O(n) over the event sequence. No re-scanning.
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

        # Update verification depth
        if et == EventType.VERIFY_EXTERNAL and event.payload.get("voice"):
            verification_depth = max(verification_depth, 4)
        elif et in _VERIFICATION_EVENTS_LEVELS:
            verification_depth = max(
                verification_depth, _VERIFICATION_EVENTS_LEVELS[et]
            )

        if et in _ANY_VERIFICATION_TYPES:
            any_verification = True

        # Update channel switches
        if et == EventType.CHANNEL_SWITCH:
            channel_switch_count += 1

        # Update context retrievals
        if et == EventType.CONTEXT_RETRIEVAL:
            context_retrievals += 1

        # Update decoy
        if et == EventType.DECOY_INTERACTION:
            decoy_interaction = True

        # Update hesitation count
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
