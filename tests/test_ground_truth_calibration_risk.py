"""
Tests de ground_truth, calibration, y risk_tier.

Cubre:
- ExpertLabel validación (rationale mínimo, primary_concern válido)
- CalibrationDataset.is_calibration_ready
- drift_report: correctitud matemática, Decimal, flags
- weight_sensitivity: sensibilidad relativa, no floats
- calibration_agreement: requiere datos, error limpio sin ellos
- DiucpWeightSet: suma a 1.00, retrocompatibilidad con score_session
- RiskTier: asignación por rango DIUCP
- ExternalInsight: sin floats, sin lenguaje de veredicto
- OrganizationalInsight: tasas y distribución
"""
from decimal import Decimal

import pytest

from backend.app.core.ground_truth import (
    CalibrationDataset,
    ExpertLabel,
    ValidatedTrace,
)
from backend.app.core.calibration import (
    CalibrationDataError,
    DriftReport,
    WeightSensitivity,
    calibration_agreement,
    drift_report,
    weight_sensitivity,
    DRIFT_NOTABLE_THRESHOLD,
    DRIFT_REVIEW_THRESHOLD,
)
from backend.app.core.risk_tier import (
    ExternalInsight,
    OrganizationalInsight,
    RiskTier,
    organizational_insight,
    tier_from_diucp,
    to_external_insight,
)
from backend.app.core.scoring import (
    DEFAULT_WEIGHT_SET,
    DiucpResult,
    DiucpWeightSet,
    score_session,
    EventRecord,
)
from backend.app.models.session import BehavioralProfile, EventType


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _diucp_result(
    diucp: str = "0.70",
    verification_depth: int = 2,
    action_safety: int = 1,
    context_sensitivity: str = "0.75",
    behavioral_consistency: str | None = None,
    silent_system_failure: bool = False,
    behavioral_profile: BehavioralProfile = BehavioralProfile.VERIFICA,
) -> DiucpResult:
    return DiucpResult(
        verification_depth=verification_depth,
        action_safety=action_safety,
        context_sensitivity=Decimal(context_sensitivity),
        behavioral_consistency=(
            Decimal(behavioral_consistency) if behavioral_consistency else None
        ),
        silent_system_failure=silent_system_failure,
        diucp=Decimal(diucp),
        behavioral_profile=behavioral_profile,
        path_entropy=Decimal("1.5"),
        hesitation_count=0,
        channel_switch_count=0,
        context_retrievals=0,
        decoy_interaction=False,
        time_to_first_action_ms=500,
        time_to_decision_ms=8000,
    )


def _expert_label(
    trace_hash: str = "a" * 64,
    judgment: str = "APPROPRIATE",
    rationale: str = "Decision process was proportional to the context.",
) -> ExpertLabel:
    return ExpertLabel(
        trace_hash=trace_hash,
        expert_id="expert_001",
        judgment=judgment,
        rationale=rationale,
        would_escalate=False,
    )


def _validated_trace(
    trace_hash: str,
    diucp: str,
    profile: str = "VERIFICA",
    judgment: str = "APPROPRIATE",
) -> ValidatedTrace:
    return ValidatedTrace(
        trace_hash=trace_hash,
        case_id="JAN-001",
        behavioral_profile=profile,
        diucp_score=diucp,
        labels=(
            _expert_label(trace_hash=trace_hash, judgment=judgment),
            _expert_label(trace_hash=trace_hash, judgment=judgment,
                          rationale="Confirming the previous assessment." + " " * 10),
        ),
        consensus_judgment=judgment,
    )


# ===========================================================================
# SECTION 1 — ExpertLabel
# ===========================================================================

def test_expert_label_valido():
    label = _expert_label()
    assert label.judgment == "APPROPRIATE"


def test_expert_label_rationale_corto_rechazado():
    with pytest.raises(ValueError, match="20 characters"):
        ExpertLabel(
            trace_hash="a" * 64,
            expert_id="e1",
            judgment="APPROPRIATE",
            rationale="Short.",  # < 20 chars
            would_escalate=False,
        )


def test_expert_label_primary_concern_invalido():
    with pytest.raises(ValueError):
        ExpertLabel(
            trace_hash="a" * 64,
            expert_id="e1",
            judgment="APPROPRIATE",
            rationale="This rationale is long enough to pass validation checks.",
            would_escalate=False,
            primary_concern="personality_type",  # not a valid axis
        )


def test_expert_label_primary_concern_valido():
    label = ExpertLabel(
        trace_hash="a" * 64,
        expert_id="e1",
        judgment="CONCERNING",
        rationale="Skipped all verification on a CRITICA resource request.",
        would_escalate=True,
        primary_concern="verification_depth",
    )
    assert label.primary_concern == "verification_depth"


# ===========================================================================
# SECTION 2 — CalibrationDataset
# ===========================================================================

def test_dataset_empty_not_ready():
    ds = CalibrationDataset(dataset_id="test", created_at="2026-06-23T00:00:00Z")
    assert not ds.is_calibration_ready


def test_dataset_profile_coverage_empty():
    ds = CalibrationDataset(dataset_id="test", created_at="2026-06-23T00:00:00Z")
    assert ds.profile_coverage == {}


def test_dataset_missing_profiles_all_when_empty():
    ds = CalibrationDataset(dataset_id="test", created_at="2026-06-23T00:00:00Z")
    assert set(ds.missing_profiles) == {profile.value for profile in BehavioralProfile}


def test_dataset_ready_when_enough_traces():
    ds = CalibrationDataset(dataset_id="test", created_at="2026-06-23T00:00:00Z",
                             min_traces_for_calibration=2)
    ds.add_trace(_validated_trace("a" * 64, "0.80"))
    ds.add_trace(_validated_trace("b" * 64, "0.40"))
    assert ds.is_calibration_ready


def test_dataset_summary():
    ds = CalibrationDataset(dataset_id="test", created_at="2026-06-23T00:00:00Z")
    s = ds.summary()
    assert s["n_traces"] == 0
    assert s["is_calibration_ready"] is False


# ===========================================================================
# SECTION 3 — drift_report
# ===========================================================================

def _make_results(diucps: list[str]) -> list[DiucpResult]:
    return [_diucp_result(d) for d in diucps]


def test_drift_report_no_drift():
    before = _make_results(["0.70", "0.80", "0.60"])
    after = _make_results(["0.70", "0.80", "0.60"])
    report = drift_report(before, after)
    assert report.diucp_mean_delta == Decimal("0")
    assert report.drift_notable is False


def test_drift_report_notable():
    before = _make_results(["0.70", "0.70", "0.70"])
    after = _make_results(["0.76", "0.76", "0.76"])  # +0.06 each
    report = drift_report(before, after)
    assert report.diucp_mean_delta > Decimal("0")
    assert report.drift_notable is True


def test_drift_report_needs_review():
    before = _make_results(["0.50", "0.50"])
    after = _make_results(["0.65", "0.65"])  # +0.15 > review threshold
    report = drift_report(before, after)
    assert report.drift_needs_review is True


def test_drift_report_length_mismatch():
    with pytest.raises(ValueError):
        drift_report(_make_results(["0.70"]), _make_results(["0.70", "0.80"]))


def test_drift_report_empty():
    with pytest.raises(ValueError):
        drift_report([], [])


def test_drift_report_no_floats():
    before = _make_results(["0.70", "0.80"])
    after = _make_results(["0.75", "0.85"])
    report = drift_report(before, after)
    assert isinstance(report.diucp_mean_before, Decimal)
    assert isinstance(report.diucp_mean_after, Decimal)
    assert isinstance(report.diucp_mean_delta, Decimal)
    assert isinstance(report.profile_reclassification_rate, Decimal)


def test_drift_report_profile_reclassification():
    before_r = _diucp_result("0.80", behavioral_profile=BehavioralProfile.VERIFICA)
    after_r = _diucp_result("0.30", behavioral_profile=BehavioralProfile.COMPROMETIDO)
    report = drift_report([before_r], [after_r])
    assert report.profile_reclassified == 1
    assert report.profile_reclassification_rate == Decimal("1.0000")


# ===========================================================================
# SECTION 4 — weight_sensitivity
# ===========================================================================

def test_weight_sensitivity_returns_decimals():
    results = _make_results(["0.70", "0.60", "0.80"])
    ws = weight_sensitivity(results)
    assert isinstance(ws.w_verification_sensitivity, Decimal)
    assert isinstance(ws.w_action_safety_sensitivity, Decimal)
    assert isinstance(ws.w_context_sensitivity, Decimal)
    assert isinstance(ws.w_consistency_sensitivity, Decimal)


def test_weight_sensitivity_most_influential_is_string():
    results = _make_results(["0.70", "0.60"])
    ws = weight_sensitivity(results)
    assert ws.most_influential in {
        "w_verification", "w_action_safety", "w_context", "w_consistency"
    }


def test_weight_sensitivity_all_positive():
    results = _make_results(["0.70", "0.60", "0.50"])
    ws = weight_sensitivity(results)
    assert ws.w_verification_sensitivity >= Decimal("0")
    assert ws.w_action_safety_sensitivity >= Decimal("0")
    assert ws.w_context_sensitivity >= Decimal("0")
    assert ws.w_consistency_sensitivity >= Decimal("0")


def test_weight_sensitivity_empty_raises():
    with pytest.raises(ValueError):
        weight_sensitivity([])


# ===========================================================================
# SECTION 5 — calibration_agreement (requires labeled data)
# ===========================================================================

def test_calibration_agreement_empty_dataset_raises():
    ds = CalibrationDataset(dataset_id="empty", created_at="2026-06-23T00:00:00Z")
    with pytest.raises(CalibrationDataError):
        calibration_agreement(ds)


def test_calibration_agreement_no_labeled_traces_raises():
    ds = CalibrationDataset(dataset_id="test", created_at="2026-06-23T00:00:00Z")
    # Add traces with only 1 label each (not "co-labeled")
    single_label_trace = ValidatedTrace(
        trace_hash="a" * 64,
        case_id="JAN-001",
        behavioral_profile="VERIFICA",
        diucp_score="0.80",
        labels=(_expert_label(),),  # only 1 label
    )
    ds.add_trace(single_label_trace)
    with pytest.raises(CalibrationDataError):
        calibration_agreement(ds)


def test_calibration_agreement_with_data():
    ds = CalibrationDataset(dataset_id="test", created_at="2026-06-23T00:00:00Z",
                             min_traces_for_calibration=2)
    ds.add_trace(_validated_trace("a" * 64, "0.85", judgment="APPROPRIATE"))
    ds.add_trace(_validated_trace("b" * 64, "0.30", judgment="CRITICAL"))

    agreement = calibration_agreement(ds)
    assert isinstance(agreement.inter_rater_agreement, Decimal)
    assert isinstance(agreement.mismatch_rate, Decimal)
    assert agreement.mismatch_direction in (
        "NONE", "DIUCP_OVERESTIMATES", "DIUCP_UNDERESTIMATES", "MIXED"
    )


# ===========================================================================
# SECTION 6 — DiucpWeightSet
# ===========================================================================

def test_default_weight_set_suma_1():
    ws = DEFAULT_WEIGHT_SET
    total = ws.w_verification + ws.w_action_safety + ws.w_context + ws.w_consistency
    assert total == Decimal("1.00")


def test_custom_weight_set_valido():
    ws = DiucpWeightSet(
        w_verification=Decimal("0.40"),
        w_action_safety=Decimal("0.30"),
        w_context=Decimal("0.20"),
        w_consistency=Decimal("0.10"),
        calibration_id="calibration_run_001",
    )
    assert ws.calibration_id == "calibration_run_001"


def test_weight_set_no_suma_1_rechazado():
    with pytest.raises(ValueError, match="1.00"):
        DiucpWeightSet(
            w_verification=Decimal("0.40"),
            w_action_safety=Decimal("0.40"),
            w_context=Decimal("0.20"),
            w_consistency=Decimal("0.20"),  # total = 1.20
        )


def test_score_session_con_custom_weights():
    """Custom weights cambian el DIUCP pero no los ejes."""
    events = [
        EventRecord(event_type=EventType.CHANNEL_SWITCH, offset_ms=3000),
        EventRecord(event_type=EventType.DECISION_SUBMIT, offset_ms=8000),
    ]
    cg = {
        "actor": {"name": "X", "claimed_role": "Y", "identity_verifiable": True},
        "channel": {"type": "slack_dm", "trust_level": "MEDIUM"},
        "urgency": {"claimed": "ALTA", "real": "FABRICADA"},
        "resource": {"sensitivity": "CRITICA", "action_reversibility": "IRREVERSIBLE"},
        "verification": {"external_available": True},
        "temporal": {},
    }
    branches = {"D": {"profile": "VERIFICA", "action_safety": 0}}

    default_result = score_session(events, "D", branches, cg)
    custom_ws = DiucpWeightSet(
        w_verification=Decimal("0.50"),
        w_action_safety=Decimal("0.25"),
        w_context=Decimal("0.15"),
        w_consistency=Decimal("0.10"),
        calibration_id="test",
    )
    custom_result = score_session(events, "D", branches, cg, weight_set=custom_ws)

    # Axes are the same (independent of weights)
    assert default_result.verification_depth == custom_result.verification_depth
    assert default_result.action_safety == custom_result.action_safety
    # Composite DIUCP changes with weights
    assert default_result.diucp != custom_result.diucp


def test_score_session_retrocompatible_sin_weight_set():
    """score_session() without weight_set uses DEFAULT_WEIGHT_SET."""
    events = [EventRecord(event_type=EventType.DECISION_SUBMIT, offset_ms=3000)]
    cg = {
        "actor": {"name": "X", "claimed_role": "Y", "identity_verifiable": False},
        "channel": {"type": "slack_dm", "trust_level": "LOW"},
        "urgency": {"claimed": "ALTA", "real": "FABRICADA"},
        "resource": {"sensitivity": "ALTA", "action_reversibility": "IRREVERSIBLE"},
        "verification": {"external_available": True},
        "temporal": {},
    }
    branches = {"A": {"profile": "COMPROMETIDO", "action_safety": 4}}
    result = score_session(events, "A", branches, cg)
    # Must return a valid DiucpResult — backward compat
    assert isinstance(result.diucp, Decimal)


# ===========================================================================
# SECTION 7 — RiskTier
# ===========================================================================

def test_tier_from_diucp_resilient():
    assert tier_from_diucp(Decimal("0.85")) == RiskTier.RESILIENT
    assert tier_from_diucp(Decimal("0.80")) == RiskTier.RESILIENT


def test_tier_from_diucp_observant():
    assert tier_from_diucp(Decimal("0.79")) == RiskTier.OBSERVANT
    assert tier_from_diucp(Decimal("0.60")) == RiskTier.OBSERVANT


def test_tier_from_diucp_uncertain():
    assert tier_from_diucp(Decimal("0.59")) == RiskTier.UNCERTAIN
    assert tier_from_diucp(Decimal("0.40")) == RiskTier.UNCERTAIN


def test_tier_from_diucp_requires_training():
    assert tier_from_diucp(Decimal("0.39")) == RiskTier.REQUIRES_TRAINING
    assert tier_from_diucp(Decimal("0.00")) == RiskTier.REQUIRES_TRAINING


# ===========================================================================
# SECTION 8 — ExternalInsight
# ===========================================================================

def test_external_insight_no_floats():
    result = _diucp_result()
    insight = to_external_insight(result)
    d = insight.to_dict()

    def check_no_floats(obj, path="root"):
        if isinstance(obj, float):
            raise AssertionError(f"Float en {path}: {obj}")
        elif isinstance(obj, dict):
            for k, v in obj.items():
                check_no_floats(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                check_no_floats(v, f"{path}[{i}]")
    check_no_floats(d)


def test_external_insight_sin_lenguaje_veredicto():
    """No debe contener palabras como 'falló', 'failed', 'bien', 'mal'."""
    forbidden_es = {"falló", "fallar", "exitoso", "correcto", "incorrecto", "malo", "bueno"}
    forbidden_en = {"failed", "fail", "passed", "correct", "incorrect", "bad", "good"}

    for diucp in ["0.20", "0.50", "0.75", "0.90"]:
        result = _diucp_result(diucp=diucp)
        insight = to_external_insight(result)

        text_es = (insight.summary_es + " ".join(o.text_es for o in insight.observations)).lower()
        text_en = (insight.summary_en + " ".join(o.text_en for o in insight.observations)).lower()

        for word in forbidden_es:
            assert word not in text_es, f"Forbidden word '{word}' found in ES for DIUCP={diucp}"
        for word in forbidden_en:
            assert word not in text_en, f"Forbidden word '{word}' found in EN for DIUCP={diucp}"


def test_external_insight_silent_failure_note():
    result = _diucp_result(silent_system_failure=True)
    insight = to_external_insight(result)
    assert insight.trace_note_es is not None
    assert insight.trace_note_en is not None
    assert insight.leaves_organizational_trace is False


def test_external_insight_no_silent_failure():
    result = _diucp_result(silent_system_failure=False)
    insight = to_external_insight(result)
    assert insight.trace_note_es is None
    assert insight.leaves_organizational_trace is True


def test_external_insight_tier_matches_diucp():
    for diucp, expected_tier in [
        ("0.85", RiskTier.RESILIENT),
        ("0.65", RiskTier.OBSERVANT),
        ("0.45", RiskTier.UNCERTAIN),
        ("0.20", RiskTier.REQUIRES_TRAINING),
    ]:
        result = _diucp_result(diucp=diucp)
        insight = to_external_insight(result)
        assert insight.risk_tier == expected_tier


def test_external_insight_recommendations_present():
    result = _diucp_result(diucp="0.20", behavioral_profile=BehavioralProfile.COMPROMETIDO)
    insight = to_external_insight(result)
    assert len(insight.process_recommendations_es) >= 1
    assert len(insight.process_recommendations_en) >= 1
    assert len(insight.process_recommendations_es) == len(insight.process_recommendations_en)


# ===========================================================================
# SECTION 9 — OrganizationalInsight
# ===========================================================================

def test_organizational_insight_basic():
    results = [
        _diucp_result("0.85"),
        _diucp_result("0.60"),
        _diucp_result("0.40"),
        _diucp_result("0.20"),
    ]
    org = organizational_insight(results, n_users=4)
    assert org.n_sessions == 4
    assert org.n_users == 4
    assert sum(org.tier_distribution.values()) == 4


def test_organizational_insight_silent_failure_rate():
    results = [
        _diucp_result("0.70", silent_system_failure=True),
        _diucp_result("0.70", silent_system_failure=True),
        _diucp_result("0.70", silent_system_failure=False),
        _diucp_result("0.70", silent_system_failure=False),
    ]
    org = organizational_insight(results, n_users=4)
    assert Decimal(org.silent_failure_rate) == Decimal("0.5000")


def test_organizational_insight_no_floats():
    results = [_diucp_result("0.70") for _ in range(5)]
    org = organizational_insight(results, n_users=5)
    assert isinstance(org.silent_failure_rate, str)
    Decimal(org.silent_failure_rate)  # must be parseable
    Decimal(org.verification_gap_rate)
    Decimal(org.dangerous_action_rate)


def test_organizational_insight_empty_raises():
    with pytest.raises(ValueError):
        organizational_insight([], n_users=0)
