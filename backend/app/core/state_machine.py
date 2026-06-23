"""
Session state machine — enforces valid lifecycle transitions.

Valid flow:
    CREATED → ACTIVE → SUBMITTED → SCORED → REPORTED

Legacy values (IN_PROGRESS, COMPLETED, ABANDONED) are accepted as inputs for
backwards compatibility but cannot be transitioned TO via this module.

Design:
- VALID_TRANSITIONS maps each status to the set of statuses it may move to.
- apply_transition() is the single enforcement point. All API endpoints that
  mutate session status call this function — never set status directly.
- require_status() is the guard for read endpoints that need a specific state.

State machine invariants:
1. No skipping states. CREATED cannot jump to SCORED.
2. Terminal states (REPORTED, ABANDONED, COMPLETED) cannot be transitioned out of.
3. Replay does NOT change state — it is a read-only forensic operation.
4. LLM narrative generation (report) triggers SCORED → REPORTED.
"""
from __future__ import annotations

from fastapi import HTTPException

from ..models.session import SessionStatus, SimulationSession


# ---------------------------------------------------------------------------
# Transition table
# ---------------------------------------------------------------------------

VALID_TRANSITIONS: dict[SessionStatus, set[SessionStatus]] = {
    SessionStatus.CREATED:    {SessionStatus.ACTIVE},
    SessionStatus.ACTIVE:     {SessionStatus.SUBMITTED},
    SessionStatus.SUBMITTED:  {SessionStatus.SCORED},
    SessionStatus.SCORED:     {SessionStatus.REPORTED},
    # Terminal states — no further transitions allowed
    SessionStatus.REPORTED:   set(),
    SessionStatus.ABANDONED:  set(),
    SessionStatus.COMPLETED:  set(),   # legacy terminal
    # Legacy non-terminal — can only move to SCORED (existing API behavior)
    SessionStatus.IN_PROGRESS: {SessionStatus.SCORED},
}

# Statuses that indicate scoring is complete (DIUCP result is stored)
_SCORED_STATUSES: frozenset[SessionStatus] = frozenset({
    SessionStatus.SCORED,
    SessionStatus.REPORTED,
    SessionStatus.COMPLETED,   # legacy: treated as scored
})


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def apply_transition(
    session: SimulationSession,
    new_status: SessionStatus,
) -> None:
    """
    Validate and apply a state transition to a session.

    Mutates session.status in place. Caller is responsible for DB commit.
    Raises HTTPException(409) if the transition is invalid.
    """
    current = session.status
    allowed = VALID_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Invalid state transition: '{current.value}' → '{new_status.value}'. "
                f"Allowed next states from '{current.value}': "
                f"{sorted(s.value for s in allowed) or ['none (terminal)']}"
            ),
        )
    session.status = new_status


def require_status(
    session: SimulationSession,
    allowed: set[SessionStatus],
    *,
    operation: str = "this operation",
) -> None:
    """
    Guard for endpoints that require a session to be in a specific state.

    Raises HTTPException(409) if session.status is not in allowed.
    Use this for read-only endpoints that need scored data (report, replay).
    """
    if session.status not in allowed:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Session '{session.id}' is in status '{session.status.value}', "
                f"which does not support {operation}. "
                f"Required status: {sorted(s.value for s in allowed)}"
            ),
        )


def is_scored(session: SimulationSession) -> bool:
    """True if the session has a stored DiucpResult (scoring is complete)."""
    return session.status in _SCORED_STATUSES
