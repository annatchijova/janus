"""
Session Noise Model — basic validity assessment for event streams.

DIUCP assumes clean event streams. In production, sessions exhibit:
  - Missing events (UI drops before submission, network truncation)
  - High invalid_event_rate (client version mismatch, prototype frontends)
  - Session truncation (no DECISION_SUBMIT — participant closed before deciding)
  - Sparse streams (too few events for reliable context_sensitivity computation)

This module quantifies session quality so DIUCP confidence can be calibrated.
A DIUCP score with high noise metrics should be treated as UNCERTAIN regardless
of the numeric value. Validity flags are surfaced in SessionCreateResponse and
in the replay audit trail.

INVARIANT: All Decimal values are strings in output (no-float invariant).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from .scoring import EventRecord, EventType
from ..config import settings


# ---------------------------------------------------------------------------
# Constants — built from config at startup (Fase 3 externalization).
# Override via JANUS_NOISE_* env vars. Restart required.
# ---------------------------------------------------------------------------

# Minimum canonical events for reliable context_sensitivity estimation
MIN_EVENTS_FOR_HIGH_CONFIDENCE: int = settings.noise_min_events_high_confidence

# If > threshold of total received events are unknown, flag HIGH_INVALID_RATE
INVALID_RATE_HIGH_THRESHOLD: Decimal = settings.noise_invalid_rate_high_threshold

# Validity flag strings
VALID             = "VALID"
TRUNCATED         = "TRUNCATED"           # No DECISION_SUBMIT event
HIGH_INVALID_RATE = "HIGH_INVALID_RATE"  # > 20% events were unknown type
SPARSE            = "SPARSE"              # < 3 canonical events
EMPTY             = "EMPTY"              # 0 canonical events


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SessionNoiseMetrics:
    """
    Quality assessment for one session's event stream.

    All Decimal fields serialized as strings (no-float invariant).
    validity_flags: non-empty list. Contains exactly VALID if no issues found.
    """
    session_id: str
    total_events_received: int   # canonical + dropped
    canonical_event_count: int   # NORMALIZED + PASSTHROUGH only
    invalid_event_count: int     # DROPPED events (unknown type only, not nav noise)
    invalid_event_rate: str      # Decimal 0-1 as string (invalid / total_received)
    session_truncated: bool      # True if no DECISION_SUBMIT in canonical events
    ui_dropoff_risk: str         # "HIGH" | "MEDIUM" | "LOW"
    missing_event_probability: str  # Decimal 0-1 estimate as string
    validity_flags: list[str]    # subset of: VALID, TRUNCATED, HIGH_INVALID_RATE, SPARSE, EMPTY

    @property
    def is_valid(self) -> bool:
        return validity_flags_valid(self.validity_flags)


def validity_flags_valid(flags: list[str]) -> bool:
    return flags == [VALID]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ui_dropoff_risk(canonical_count: int) -> str:
    """
    Estimate UI drop-off risk from canonical event count.
    Very few events may indicate session was truncated by network/UI error.
    """
    if canonical_count == 0:
        return "HIGH"
    if canonical_count < MIN_EVENTS_FOR_HIGH_CONFIDENCE:
        return "MEDIUM"
    return "LOW"


def _missing_event_probability(
    canonical_count: int,
    session_truncated: bool,
    invalid_rate: Decimal,
) -> Decimal:
    """
    Estimate probability that relevant events are missing from this stream.
    Simple model — not ML. Calibrate with labeled dataset.
    """
    if canonical_count == 0:
        return Decimal("0.9000")
    if session_truncated and canonical_count < MIN_EVENTS_FOR_HIGH_CONFIDENCE:
        return Decimal("0.7000")
    if session_truncated:
        return Decimal("0.4000")
    if canonical_count < MIN_EVENTS_FOR_HIGH_CONFIDENCE:
        return Decimal("0.2000")
    if invalid_rate > INVALID_RATE_HIGH_THRESHOLD:
        return Decimal("0.1500")
    return Decimal("0.0500")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_noise_metrics(
    session_id: str,
    canonical_events: list[EventRecord],
    invalid_event_count: int,
    total_events_received: int,
) -> SessionNoiseMetrics:
    """
    Compute noise metrics for a session.

    Args:
        session_id: Session identifier (str).
        canonical_events: Scored events after normalization.
        invalid_event_count: Events dropped due to unknown raw_type
                             (NOT nav noise like SCROLL — those are correct drops).
        total_events_received: All events submitted by client.

    Returns:
        SessionNoiseMetrics with quality assessment and validity flags.
    """
    canonical_count = len(canonical_events)

    # Invalid rate over total received
    if total_events_received > 0:
        invalid_rate = (
            Decimal(invalid_event_count) / Decimal(total_events_received)
        ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    else:
        invalid_rate = Decimal("0")

    # Truncation: no DECISION_SUBMIT in canonical stream
    session_truncated = not any(
        e.event_type == EventType.DECISION_SUBMIT for e in canonical_events
    )

    dropoff_risk = _ui_dropoff_risk(canonical_count)
    missing_prob = _missing_event_probability(canonical_count, session_truncated, invalid_rate)

    # Validity flags
    flags: list[str] = []
    if canonical_count == 0:
        flags.append(EMPTY)
    elif canonical_count < MIN_EVENTS_FOR_HIGH_CONFIDENCE:
        flags.append(SPARSE)
    if session_truncated:
        flags.append(TRUNCATED)
    if invalid_rate > INVALID_RATE_HIGH_THRESHOLD:
        flags.append(HIGH_INVALID_RATE)
    if not flags:
        flags.append(VALID)

    return SessionNoiseMetrics(
        session_id=session_id,
        total_events_received=total_events_received,
        canonical_event_count=canonical_count,
        invalid_event_count=invalid_event_count,
        invalid_event_rate=str(invalid_rate),
        session_truncated=session_truncated,
        ui_dropoff_risk=dropoff_risk,
        missing_event_probability=str(missing_prob),
        validity_flags=flags,
    )
