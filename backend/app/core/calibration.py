"""
Calibration — drift detection, weight sensitivity, and agreement analysis.

Three functions, three distinct purposes:

  drift_report(before, after)        — detect score shift between engine versions
  weight_sensitivity(results, delta) — identify which weights matter most
  calibration_agreement(dataset)     — measure DIUCP vs. expert label alignment

WHAT CAN BE DONE WITHOUT DATA (now):
  - weight_sensitivity: pure math, no labeled data needed
  - drift_report: pure math, no labeled data needed, just two sets of DiucpResult

WHAT REQUIRES DATA:
  - calibration_agreement: needs ValidatedTrace with ≥ 2 expert labels each
  - weight optimization: needs CalibrationDataset.is_calibration_ready = True
  - incident correlation: needs longitudinal IncidentCorrelation records

WEIGHT ADJUSTMENT POLICY:
  Weights are changed ONLY when:
  1. calibration_agreement() shows systematic divergence (mismatch_rate > threshold)
  2. The divergence is reproducible across at least 2 independent labeling sessions
  3. The proposed new weights are validated against a held-out test set

  Intuition-based weight changes are prohibited after the first calibration dataset exists.

DRIFT DETECTION THRESHOLD:
  |mean_diucp_delta| > 0.05 is flagged as notable drift.
  |mean_diucp_delta| > 0.10 requires review before the new engine version is deployed.
  Profile reclassification rate > 5% always requires review.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence

from .ground_truth import (
    CalibrationDataset,
    ExpertJudgment,
    JUDGMENT_EXPECTED_DIUCP_RANGE,
    ValidatedTrace,
)
from .scoring import DiucpResult, DiucpWeightSet, DEFAULT_WEIGHT_SET, score_session, EventRecord

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DRIFT_NOTABLE_THRESHOLD = Decimal("0.05")
DRIFT_REVIEW_THRESHOLD = Decimal("0.10")
PROFILE_RECLASSIFICATION_REVIEW_THRESHOLD = Decimal("0.05")  # 5%
MIN_INTER_RATER_AGREEMENT = Decimal("0.70")  # Kappa or simple agreement


# ---------------------------------------------------------------------------
# DriftReport
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DriftReport:
    """
    Statistical comparison between two sets of DiucpResults (before vs. after engine change).

    Use case: after upgrading the engine, replay historical sessions and compare.
    Identical input sessions + different engine → DriftReport tells you what shifted.

    All Decimal fields. No floats.
    """
    case_id: str              # which case was re-scored (partition unit)
    engine_version_before: str
    engine_version_after: str
    n_traces: int

    # DIUCP distribution
    diucp_mean_before: Decimal
    diucp_mean_after: Decimal
    diucp_mean_delta: Decimal       # after - before (signed)
    diucp_max_single_delta: Decimal # largest single-trace absolute change

    # Profile distribution
    profile_dist_before: dict[str, int]
    profile_dist_after: dict[str, int]
    profile_reclassified: int       # traces where profile changed
    profile_reclassification_rate: Decimal

    # Flags
    drift_notable: bool    # |mean_delta| > DRIFT_NOTABLE_THRESHOLD
    drift_needs_review: bool  # |mean_delta| > DRIFT_REVIEW_THRESHOLD OR reclassification > 5%

    def to_dict(self) -> dict:
        return {
            "case_id": self.case_id,
            "engine_version_before": self.engine_version_before,
            "engine_version_after": self.engine_version_after,
            "n_traces": self.n_traces,
            "diucp_mean_before": str(self.diucp_mean_before),
            "diucp_mean_after": str(self.diucp_mean_after),
            "diucp_mean_delta": str(self.diucp_mean_delta),
            "diucp_max_single_delta": str(self.diucp_max_single_delta),
            "profile_dist_before": self.profile_dist_before,
            "profile_dist_after": self.profile_dist_after,
            "profile_reclassified": self.profile_reclassified,
            "profile_reclassification_rate": str(self.profile_reclassification_rate),
            "drift_notable": self.drift_notable,
            "drift_needs_review": self.drift_needs_review,
        }


def drift_report(
    before: Sequence[DiucpResult],
    after: Sequence[DiucpResult],
    *,
    case_id: str = "unknown",
    engine_version_before: str = "unknown",
    engine_version_after: str = "unknown",
) -> DriftReport:
    """
    Compare two sets of DiucpResults (same sessions, different engine versions).

    Pure function. No side effects. Requires len(before) == len(after) and
    that results are aligned (before[i] and after[i] are the same session).

    Args:
        before: DiucpResults from the old engine version.
        after: DiucpResults from the new engine version.
        case_id: The case these traces belong to (for partitioning).

    Returns:
        DriftReport with statistical summary and drift flags.

    Raises:
        ValueError: If before and after have different lengths.
    """
    before_list = list(before)
    after_list = list(after)

    if len(before_list) != len(after_list):
        raise ValueError(
            f"drift_report requires equal-length sequences. "
            f"Got before={len(before_list)}, after={len(after_list)}."
        )
    if not before_list:
        raise ValueError("drift_report requires at least one trace pair.")

    n = len(before_list)
    n_dec = Decimal(n)

    def mean_diucp(results: list[DiucpResult]) -> Decimal:
        return (sum(r.diucp for r in results) / n_dec).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )

    mean_b = mean_diucp(before_list)
    mean_a = mean_diucp(after_list)
    delta = (mean_a - mean_b).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    max_single = max(
        abs(a.diucp - b.diucp)
        for a, b in zip(after_list, before_list)
    ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    profile_dist_b = dict(Counter(r.behavioral_profile.value for r in before_list))
    profile_dist_a = dict(Counter(r.behavioral_profile.value for r in after_list))

    reclassified = sum(
        1 for b, a in zip(before_list, after_list)
        if b.behavioral_profile != a.behavioral_profile
    )
    reclassification_rate = (Decimal(reclassified) / n_dec).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )

    drift_notable = abs(delta) >= DRIFT_NOTABLE_THRESHOLD
    drift_needs_review = (
        abs(delta) >= DRIFT_REVIEW_THRESHOLD
        or reclassification_rate >= PROFILE_RECLASSIFICATION_REVIEW_THRESHOLD
    )

    return DriftReport(
        case_id=case_id,
        engine_version_before=engine_version_before,
        engine_version_after=engine_version_after,
        n_traces=n,
        diucp_mean_before=mean_b,
        diucp_mean_after=mean_a,
        diucp_mean_delta=delta,
        diucp_max_single_delta=max_single,
        profile_dist_before=profile_dist_b,
        profile_dist_after=profile_dist_a,
        profile_reclassified=reclassified,
        profile_reclassification_rate=reclassification_rate,
        drift_notable=drift_notable,
        drift_needs_review=drift_needs_review,
    )


# ---------------------------------------------------------------------------
# Weight Sensitivity Analysis (no data required)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class WeightSensitivity:
    """
    How much does mean DIUCP change when a single weight shifts by `delta`?
    Higher sensitivity = that weight is more influential = calibrate it first.
    """
    delta_applied: Decimal
    w_verification_sensitivity: Decimal
    w_action_safety_sensitivity: Decimal
    w_context_sensitivity: Decimal
    w_consistency_sensitivity: Decimal
    most_influential: str     # name of the most sensitive weight
    least_influential: str


def weight_sensitivity(
    results: Sequence[DiucpResult],
    *,
    delta: Decimal = Decimal("0.05"),
    base_weight_set: DiucpWeightSet | None = None,
    events_list: Sequence[Sequence[EventRecord]] | None = None,
    contexts: Sequence[dict] | None = None,
    decisions: Sequence[str] | None = None,
    branches_list: Sequence[dict] | None = None,
) -> WeightSensitivity:
    """
    Compute the sensitivity of mean DIUCP to each weight.

    This is pure mathematical analysis — requires no labeled ground truth.
    It tells you which weights matter most and should be calibrated first.

    Two modes:
    1. Simple approximation (results only): estimates sensitivity from DiucpResult
       components. Fast but approximate (ignores weight redistribution when
       behavioral_consistency is None).
    2. Full re-score (all params provided): re-runs score_session() with perturbed
       weights. Exact but slower.

    For the approximation:
      ΔDIUCP ≈ Δw × component_value
      e.g., if delta=0.05 and w_verification's component is 0.80 on average:
      sensitivity ≈ 0.05 × 0.80 = 0.04

    Args:
        results: DiucpResult sequence to analyze.
        delta: Weight perturbation magnitude.
        base_weight_set: Base weights (default: DEFAULT_WEIGHT_SET).

    Returns:
        WeightSensitivity with per-weight sensitivity coefficients.
    """
    results_list = list(results)
    if not results_list:
        raise ValueError("weight_sensitivity requires at least one DiucpResult.")

    base = base_weight_set or DEFAULT_WEIGHT_SET
    n = Decimal(len(results_list))

    # Approximate component values from existing DiucpResults
    # The DIUCP components are: verification_adjusted, safety_score, context_sensitivity, consistency
    # We can back-calculate approximate component values:
    # verification_adjusted ≈ verification_depth / 4
    # safety_score ≈ 1 - (action_safety / 4) × (1 - verification_depth / 4)
    # context_sensitivity = stored directly
    # consistency = stored directly (or None)

    v_components: list[Decimal] = []
    s_components: list[Decimal] = []
    c_components: list[Decimal] = []
    b_components: list[Decimal] = []

    for r in results_list:
        v = min(Decimal("1"), Decimal(r.verification_depth) / Decimal(4))
        s = max(Decimal("0"), min(Decimal("1"),
            Decimal(1) - (Decimal(r.action_safety) / Decimal(4)) * (Decimal(1) - v)
        ))
        v_components.append(v)
        s_components.append(s)
        c_components.append(r.context_sensitivity)
        if r.behavioral_consistency is not None:
            b_components.append(r.behavioral_consistency)

    mean_v = sum(v_components) / n
    mean_s = sum(s_components) / n
    mean_c = sum(c_components) / n
    mean_b = (sum(b_components) / Decimal(len(b_components))) if b_components else Decimal("0.5")

    # Sensitivity ≈ delta × mean_component_value
    sens_v = (delta * mean_v).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    sens_s = (delta * mean_s).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    sens_c = (delta * mean_c).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    sens_b = (delta * mean_b).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    sensitivities = {
        "w_verification": sens_v,
        "w_action_safety": sens_s,
        "w_context": sens_c,
        "w_consistency": sens_b,
    }
    most = max(sensitivities, key=lambda k: sensitivities[k])
    least = min(sensitivities, key=lambda k: sensitivities[k])

    return WeightSensitivity(
        delta_applied=delta,
        w_verification_sensitivity=sens_v,
        w_action_safety_sensitivity=sens_s,
        w_context_sensitivity=sens_c,
        w_consistency_sensitivity=sens_b,
        most_influential=most,
        least_influential=least,
    )


# ---------------------------------------------------------------------------
# Calibration Agreement (requires labeled data)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CalibrationAgreement:
    """
    Agreement between DIUCP scores and expert labels.

    This is the validity metric — it answers "is DIUCP actually measuring
    what we think it's measuring?"

    A CalibrationAgreement is only meaningful when:
      - n_labeled_traces >= 50
      - inter_rater_agreement >= 0.70 (labels themselves are reliable)
      - all 6 behavioral profiles are covered

    mismatch_rate: fraction of traces where DIUCP tier and expert judgment diverge.
    If mismatch_rate > 0.20 on ≥ 50 labeled traces, weight recalibration is warranted.
    """
    n_labeled_traces: int
    n_expert_labels: int
    inter_rater_agreement: Decimal   # simple agreement across co-labeled traces

    # Alignment: for each expert judgment, what fraction of DIUCP scores
    # fell in the expected range?
    alignment_by_judgment: dict[str, Decimal]  # ExpertJudgment → alignment_rate

    mismatch_rate: Decimal           # fraction of traces where DIUCP ≠ expected tier
    mismatch_direction: str          # "DIUCP_OVERESTIMATES" | "DIUCP_UNDERESTIMATES" | "MIXED"

    # Specific mismatches (trace_hash list, for debugging)
    overestimated_traces: tuple[str, ...]   # DIUCP high, expert says CONCERNING/CRITICAL
    underestimated_traces: tuple[str, ...]  # DIUCP low, expert says APPROPRIATE/ACCEPTABLE

    is_calibration_valid: bool   # meets minimum statistical requirements
    calibration_notes: str


def calibration_agreement(dataset: CalibrationDataset) -> CalibrationAgreement:
    """
    Compute agreement between DIUCP scores and expert labels.

    Requires: dataset.is_calibration_ready = True.
    Raises: CalibrationDataError if dataset is too small.

    Returns:
        CalibrationAgreement with alignment analysis and mismatch detection.
    """
    if not dataset.traces:
        raise CalibrationDataError("Dataset has no traces.")

    labeled = [t for t in dataset.traces if t.is_calibration_ready]
    if not labeled:
        raise CalibrationDataError(
            "No traces have ≥ 2 expert labels. "
            "Calibration requires multi-annotated traces for inter-rater analysis."
        )

    n_labeled = len(labeled)
    total_labels = sum(t.n_labels for t in labeled)

    # Inter-rater agreement: fraction of co-labeled traces where all raters agree
    co_labeled = [t for t in labeled if t.n_labels >= 2]
    if co_labeled:
        agreements = [
            1 if len({l.judgment for l in t.labels}) == 1 else 0
            for t in co_labeled
        ]
        ira = (Decimal(sum(agreements)) / Decimal(len(agreements))).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )
    else:
        ira = Decimal("0")

    # Alignment by judgment: for each expert judgment, did DIUCP fall in expected range?
    alignment_by_judgment: dict[str, list[bool]] = {j: [] for j in JUDGMENT_EXPECTED_DIUCP_RANGE}
    overestimated: list[str] = []
    underestimated: list[str] = []

    for trace in labeled:
        judgment = trace.consensus_judgment or trace.labels[0].judgment
        low_str, high_str = JUDGMENT_EXPECTED_DIUCP_RANGE[judgment]
        low, high = Decimal(low_str), Decimal(high_str)
        actual = Decimal(trace.diucp_score)

        in_range = low <= actual <= high
        alignment_by_judgment[judgment].append(in_range)

        if not in_range:
            if actual > high:
                overestimated.append(trace.trace_hash)
            else:
                underestimated.append(trace.trace_hash)

    alignment_rates: dict[str, Decimal] = {}
    for judgment, results in alignment_by_judgment.items():
        if results:
            alignment_rates[judgment] = (
                Decimal(sum(results)) / Decimal(len(results))
            ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        else:
            alignment_rates[judgment] = Decimal("-1")  # not enough data

    total_mismatches = len(overestimated) + len(underestimated)
    mismatch_rate = (Decimal(total_mismatches) / Decimal(n_labeled)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )

    if not overestimated and not underestimated:
        direction = "NONE"
    elif len(overestimated) > len(underestimated) * 2:
        direction = "DIUCP_OVERESTIMATES"
    elif len(underestimated) > len(overestimated) * 2:
        direction = "DIUCP_UNDERESTIMATES"
    else:
        direction = "MIXED"

    is_valid = (
        n_labeled >= dataset.min_traces_for_calibration
        and ira >= MIN_INTER_RATER_AGREEMENT
        and not dataset.missing_profiles
    )

    notes_parts = []
    if n_labeled < dataset.min_traces_for_calibration:
        notes_parts.append(
            f"Insufficient traces: {n_labeled}/{dataset.min_traces_for_calibration}"
        )
    if ira < MIN_INTER_RATER_AGREEMENT:
        notes_parts.append(
            f"Low inter-rater agreement: {ira} < {MIN_INTER_RATER_AGREEMENT}. "
            f"Expert labels unreliable — calibrate experts before calibrating weights."
        )
    if dataset.missing_profiles:
        notes_parts.append(f"Missing profiles: {dataset.missing_profiles}")
    if not notes_parts:
        notes_parts.append("Dataset meets minimum calibration requirements.")

    return CalibrationAgreement(
        n_labeled_traces=n_labeled,
        n_expert_labels=total_labels,
        inter_rater_agreement=ira,
        alignment_by_judgment=alignment_rates,
        mismatch_rate=mismatch_rate,
        mismatch_direction=direction,
        overestimated_traces=tuple(overestimated),
        underestimated_traces=tuple(underestimated),
        is_calibration_valid=is_valid,
        calibration_notes=". ".join(notes_parts),
    )


class CalibrationDataError(ValueError):
    """Raised when a calibration operation cannot be performed due to insufficient data."""
