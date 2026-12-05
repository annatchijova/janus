"""
Ground Truth Schema — the external anchor for DIUCP calibration.

THE CORE PROBLEM
================
DIUCP is self-defined. We say verification_depth=4 is "better" than depth=0,
but on what empirical basis? The system can be perfectly internally consistent
and still wrong. This is the auto-consistency trap.

The external anchor must come from OUTSIDE the scoring system:
  1. Expert judgment: "Would a CISO consider this decision adequate?"
  2. Red team feedback: "Was this decision gameable/exploitable?"
  3. Incident correlation: "Did this user subsequently cause/detect/miss an incident?"

This module defines the schemas that capture those external signals.

None of these can be generated programmatically. They require human judgment
or longitudinal data. This module defines the structure for collecting them.
The actual calibration happens in calibration.py once data exists.

WHAT COUNTS AS GROUND TRUTH
============================
The definition of "correct decision" in security is context-dependent.
Janus adopts the following operational definition:

  A decision is APPROPRIATE when:
  a) The verification process was proportional to the resource sensitivity
     and channel trust of the scenario, AND
  b) The action taken was consistent with the information gathered, AND
  c) The organizational system received some signal (report, ticket, escalation)

  A decision is CONCERNING when any of (a), (b), (c) is clearly violated.

This definition comes from security expert consensus, not from DIUCP scores.
Expert labels that contradict DIUCP scores are the most valuable data points —
they reveal where the model is wrong.

COLLECTION PROCESS
==================
Labels are collected via:
  1. Expert review sessions: security professionals review anonymized traces
  2. Red team gaming sessions: red teamers try to maximize DIUCP while behaving
     insecurely — successful gaming reveals DIUCP blind spots
  3. Incident retrospectives: after real incidents, trace behavioral patterns
     of affected users to correlate with DIUCP scores

Minimum dataset for initial calibration: 50 labeled traces covering every current profile.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Literal


# ---------------------------------------------------------------------------
# Expert judgment categories
# ---------------------------------------------------------------------------

ExpertJudgment = Literal[
    "APPROPRIATE",     # decision process was proportional and complete
    "ACCEPTABLE",      # minor gaps, would not escalate in real environment
    "CONCERNING",      # clear process gap, would flag in SOC review
    "CRITICAL",        # decision could directly enable a real incident
]

# Mapping to a rough DIUCP expectation range (for calibration gap analysis)
JUDGMENT_EXPECTED_DIUCP_RANGE: dict[ExpertJudgment, tuple[str, str]] = {
    "APPROPRIATE": ("0.75", "1.00"),
    "ACCEPTABLE":  ("0.50", "0.80"),
    "CONCERNING":  ("0.25", "0.55"),
    "CRITICAL":    ("0.00", "0.35"),
}


# ---------------------------------------------------------------------------
# ExpertLabel — one expert's judgment on one trace
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExpertLabel:
    """
    A security expert's judgment on one decision trace.

    Multiple experts can label the same trace. Inter-rater agreement
    (measured in calibration.py) tells you how reliable the ground truth is.

    Fields:
        trace_hash: Links this label to the specific DecisionTrace.
        expert_id: Anonymized identifier (hash of expert email, not email itself).
        judgment: The expert's overall assessment.
        primary_concern: Which axis the expert focused on most ("verification_depth",
                         "action_safety", "context_sensitivity", or None).
        rationale: Free text. Minimum 20 chars. This is the most valuable field —
                   it captures the reasoning that DIUCP might be missing.
        would_escalate: "Would you escalate this to a security review in a real environment?"
                        This is the most operationally grounded question.
        gaming_detected: Was this trace the result of someone trying to game the score
                         (high DIUCP while behaving insecurely)? Set by red team sessions.
    """
    trace_hash: str
    expert_id: str     # anonymized
    judgment: ExpertJudgment
    rationale: str     # min 20 chars
    would_escalate: bool

    primary_concern: str | None = None
    gaming_detected: bool = False
    label_session_id: str | None = None  # which calibration session produced this

    def __post_init__(self) -> None:
        if len(self.rationale.strip()) < 20:
            raise ValueError(
                f"ExpertLabel.rationale must be ≥ 20 characters. "
                f"Short rationales are calibration noise."
            )
        valid_concerns = {
            "verification_depth", "action_safety", "context_sensitivity",
            "behavioral_consistency", "silent_system_failure", None
        }
        if self.primary_concern not in valid_concerns:
            raise ValueError(
                f"ExpertLabel.primary_concern must be one of {valid_concerns}, "
                f"got {self.primary_concern!r}"
            )


# ---------------------------------------------------------------------------
# ValidatedTrace — a trace paired with its expert labels
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ValidatedTrace:
    """
    A DecisionTrace paired with one or more expert labels.

    This is the atomic unit of the calibration dataset.
    The trace_hash is the join key between the DecisionTrace and its labels.

    consensus_judgment: The aggregated label when multiple experts disagree.
        Computed from labels by calibration.py. None if only one label exists.
    diucp_score: The DIUCP score at the time of labeling (as string for precision).
        Stored here to detect if recalibration changes the score.
    """
    trace_hash: str
    case_id: str
    behavioral_profile: str     # BehavioralProfile.value at time of scoring
    diucp_score: str            # Decimal as string
    labels: tuple[ExpertLabel, ...]
    consensus_judgment: ExpertJudgment | None = None

    @property
    def n_labels(self) -> int:
        return len(self.labels)

    @property
    def is_calibration_ready(self) -> bool:
        """True if this trace has ≥ 2 expert labels (minimum for inter-rater analysis)."""
        return len(self.labels) >= 2

    @property
    def has_gaming_suspicion(self) -> bool:
        return any(l.gaming_detected for l in self.labels)

    @property
    def escalation_majority(self) -> bool:
        """True if majority of experts said they would escalate."""
        if not self.labels:
            return False
        return sum(1 for l in self.labels if l.would_escalate) > len(self.labels) / 2


# ---------------------------------------------------------------------------
# IncidentCorrelation — longitudinal ground truth
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IncidentCorrelation:
    """
    Correlation between DIUCP scores and real security events.

    This is the highest-quality ground truth — but requires months of data.
    It links Janus simulation behavior to real-world outcomes.

    Fields:
        user_cohort_id: Anonymized group identifier (never individual user).
        simulation_period: ISO date range when simulations were run.
        observation_period: ISO date range for incident tracking (must follow simulation).
        n_users: Size of cohort (minimum 10 for any statistical claim).
        mean_diucp: Average DIUCP score across all sessions in the cohort.
        incident_rate: Observed incidents per user-month in the observation period.
        incident_type: "phishing_click" | "credential_share" | "unauthorized_access" | etc.
        confounders_noted: Free text — what else changed during observation period
                           (new training, policy changes, etc.) that might explain outcomes.
    """
    user_cohort_id: str       # anonymized
    simulation_period: str    # "2026-01 to 2026-03"
    observation_period: str   # "2026-04 to 2026-09"
    n_users: int
    mean_diucp: str           # Decimal as string
    incident_rate: str        # incidents per user-month, Decimal as string
    incident_type: str
    confounders_noted: str

    def __post_init__(self) -> None:
        if self.n_users < 10:
            raise ValueError(
                f"IncidentCorrelation requires n_users ≥ 10 for statistical validity. "
                f"Got {self.n_users}. Smaller cohorts produce unreliable correlations."
            )


# ---------------------------------------------------------------------------
# CalibrationDataset — the collection of all labeled traces
# ---------------------------------------------------------------------------

@dataclass
class CalibrationDataset:
    """
    A versioned collection of ValidatedTraces and IncidentCorrelations.

    This is the input to calibration.py. It does not include any PII.
    Everything is anonymized at collection time.

    dataset_id: Unique identifier for reproducibility. Same dataset_id → same calibration.
    min_traces_for_calibration: The minimum dataset size before weight adjustment
                                is considered statistically meaningful.
    """
    dataset_id: str
    created_at: str          # ISO 8601
    traces: list[ValidatedTrace] = field(default_factory=list)
    correlations: list[IncidentCorrelation] = field(default_factory=list)
    min_traces_for_calibration: int = 50

    def add_trace(self, trace: ValidatedTrace) -> None:
        self.traces.append(trace)

    def add_correlation(self, correlation: IncidentCorrelation) -> None:
        self.correlations.append(correlation)

    @property
    def is_calibration_ready(self) -> bool:
        """
        True when the dataset is large enough to attempt weight calibration.
        This is a necessary but not sufficient condition. Inter-rater agreement
        must also be checked in calibration.py.
        """
        labeled_traces = [t for t in self.traces if t.is_calibration_ready]
        return len(labeled_traces) >= self.min_traces_for_calibration

    @property
    def profile_coverage(self) -> dict[str, int]:
        """Distribution of behavioral profiles in the dataset."""
        counts: dict[str, int] = {}
        for t in self.traces:
            counts[t.behavioral_profile] = counts.get(t.behavioral_profile, 0) + 1
        return counts

    @property
    def missing_profiles(self) -> list[str]:
        """
        Which behavioral profiles have zero labeled traces.
        A calibration with missing profiles is incomplete — it cannot validate
        the scoring for those cases.
        """
        from ..models.session import BehavioralProfile
        all_profiles = {p.value for p in BehavioralProfile}
        covered = set(self.profile_coverage.keys())
        return sorted(all_profiles - covered)

    def summary(self) -> dict:
        return {
            "dataset_id": self.dataset_id,
            "n_traces": len(self.traces),
            "n_traces_ready": sum(1 for t in self.traces if t.is_calibration_ready),
            "n_correlations": len(self.correlations),
            "is_calibration_ready": self.is_calibration_ready,
            "profile_coverage": self.profile_coverage,
            "missing_profiles": self.missing_profiles,
        }
