"""
Replay Engine — re-execute scoring from stored raw events.

The replay system is what makes DIUCP auditable at scale:

    Replay(session_id, engine_version) → DecisionTrace'

Use cases:
  1. Debug: reproduce a specific session's scoring exactly.
  2. Engine upgrade: re-score historical sessions with a new DIUCP version.
     Compare old_trace.axis_values vs new_trace.axis_values to understand drift.
  3. Normalization rule change: re-normalize raw events and re-score.
  4. A/B testing: compare two engine_versions on the same session cohort.

STATELESSNESS INVARIANT:
    replay() is a pure function. No caches, no global state, no DB calls.
    Given identical inputs, it always produces identical output.
    This is the property that makes audit and debugging deterministic.

PARTITIONING NOTE:
    Replay is most efficient when partitioned by case_id (not user_id).
    All sessions for a given case share the same case_branches and context_graph,
    allowing batch replay without re-loading case data per user.

REPLAY CHAIN:
    original → trace_version=1, parent_trace_id=None
    replay_1 → trace_version=2, parent_trace_id=original.session_id
    replay_2 → trace_version=3, parent_trace_id=original.session_id (always original)

    The parent always points to the original session, not the previous replay.
    This prevents unbounded chain growth in storage.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Sequence

from .context_graph import ContextGraph
from .decision_trace import DecisionTrace
from .event_normalizer import RawEvent, normalize_batch
from .schema_version import DIUCP_SPEC_VERSION, check_compatibility
from .scoring import EventRecord


# ---------------------------------------------------------------------------
# ReplayRequest — input contract
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ReplayRequest:
    """
    All inputs needed to replay a session.

    raw_events: The original UI-level events as stored in the database.
                Stored as tuple to be consistent with DecisionTrace.events.

    canonical_events: Pre-normalized events. If provided, raw_events is ignored
                      for scoring (but stored for reference). Provide one or
                      the other, not both being meaningful simultaneously.
                      If both are None/empty, raises ReplayError.

    engine_version: The DIUCP spec version to use. Must be in schema registry.
                    Defaults to current engine version.

    original_session_id: UUID of the original session. Used to set parent_trace_id
                         on the resulting trace (keeping the replay chain traceable).
    """
    case_id: str
    case_hash: str
    decision_path: str
    case_branches: dict
    context_graph: ContextGraph

    raw_events: tuple[RawEvent, ...] = field(default_factory=tuple)
    canonical_events: tuple[EventRecord, ...] | None = None

    prior_consistency: Decimal | None = None
    engine_version: str = field(default=DIUCP_SPEC_VERSION)
    original_session_id: uuid.UUID | None = None
    new_session_id: uuid.UUID | None = None   # if None, a fresh UUID is generated


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class ReplayError(ValueError):
    """Raised when a replay cannot be executed due to invalid inputs."""


# ---------------------------------------------------------------------------
# Comparison helper
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ReplayDiff:
    """
    Comparison between an original trace and a replayed trace.

    Shows which axis values changed (if any) when scoring rules changed.
    Used for engine upgrade validation.
    """
    original_trace_hash: str
    replayed_trace_hash: str
    original_engine_version: str
    replayed_engine_version: str

    verification_depth_changed: bool
    action_safety_changed: bool
    context_sensitivity_changed: bool
    behavioral_consistency_changed: bool
    silent_failure_changed: bool
    diucp_changed: bool
    profile_changed: bool

    diucp_delta: Decimal   # replayed.diucp - original.diucp
    any_change: bool

    @classmethod
    def compare(cls, original: DecisionTrace, replayed: DecisionTrace) -> "ReplayDiff":
        oa, ra = original.axis_values, replayed.axis_values
        diucp_delta = ra.diucp - oa.diucp
        return cls(
            original_trace_hash=original.trace_hash,
            replayed_trace_hash=replayed.trace_hash,
            original_engine_version=original.engine_version,
            replayed_engine_version=replayed.engine_version,
            verification_depth_changed=oa.verification_depth != ra.verification_depth,
            action_safety_changed=oa.action_safety != ra.action_safety,
            context_sensitivity_changed=oa.context_sensitivity != ra.context_sensitivity,
            behavioral_consistency_changed=oa.behavioral_consistency != ra.behavioral_consistency,
            silent_failure_changed=oa.silent_system_failure != ra.silent_system_failure,
            diucp_changed=oa.diucp != ra.diucp,
            profile_changed=oa.behavioral_profile != ra.behavioral_profile,
            diucp_delta=diucp_delta,
            any_change=any([
                oa.verification_depth != ra.verification_depth,
                oa.action_safety != ra.action_safety,
                oa.context_sensitivity != ra.context_sensitivity,
                oa.diucp != ra.diucp,
                oa.behavioral_profile != ra.behavioral_profile,
            ]),
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def replay(
    request: ReplayRequest,
    *,
    trace_version: int = 2,
) -> DecisionTrace:
    """
    Re-execute scoring from a ReplayRequest.

    Pure function. No side effects. No DB calls. No LLM calls.

    Steps:
      1. Validate engine_version against schema registry.
      2. Resolve events: use canonical_events if provided, else normalize raw_events.
      3. Build a new DecisionTrace with trace_version > 1 and parent_trace_id set.

    Args:
        request: ReplayRequest with all inputs.
        trace_version: Version number for the new trace (default 2).
                       Pass 1 only for initial builds (use DecisionTrace.build() instead).

    Returns:
        DecisionTrace — new, immutable, with trace_version set and parent_trace_id
        pointing to the original session.

    Raises:
        ReplayError: No events provided, or engine_version incompatible.
    """
    # Validate engine version
    try:
        check_compatibility("diucp_spec", request.engine_version)
    except Exception as exc:
        raise ReplayError(f"Engine version validation failed: {exc}") from exc

    # Resolve events
    if request.canonical_events is not None and len(request.canonical_events) > 0:
        events: Sequence[EventRecord] = request.canonical_events
    elif request.raw_events:
        events = normalize_batch(request.raw_events)
    else:
        raise ReplayError(
            "ReplayRequest must provide either raw_events or canonical_events."
        )

    new_session_id = request.new_session_id or uuid.uuid4()

    return DecisionTrace.build(
        session_id=new_session_id,
        case_id=request.case_id,
        case_hash=request.case_hash,
        events=events,
        decision_path=request.decision_path,
        case_branches=request.case_branches,
        context_graph=request.context_graph,
        prior_consistency=request.prior_consistency,
        engine_version=request.engine_version,
        trace_version=trace_version,
        parent_trace_id=request.original_session_id,
    )


def replay_and_compare(
    original: DecisionTrace,
    request: ReplayRequest,
) -> tuple[DecisionTrace, ReplayDiff]:
    """
    Replay and immediately compute the diff against the original.

    Convenience wrapper for engine upgrade validation.

    Returns:
        (new_trace, diff) — where diff describes what changed.
    """
    new_trace = replay(request, trace_version=original.trace_version + 1)
    diff = ReplayDiff.compare(original, new_trace)
    return new_trace, diff
