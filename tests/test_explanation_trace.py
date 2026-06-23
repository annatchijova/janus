"""
Unit tests for build_explanation_trace() in backend/app/core/explanation_trace.py.

Contract verified:
- explanation_version matches EXPLANATION_TRACE_VERSION constant
- session_id and trace_hash propagate from DecisionTrace
- axis_breakdown has 3 or 4 axes
- all required axes present by name
- to_dict() contains no floats
- Decimal values serialized as strings (parseable with Decimal())
- score_contribution values are non-negative
- event_attribution_map is empty when no events provided
- counterfactual signals present when verification gap exists
- max_severity is a valid value
- event_attribution_map populated with axis_contributions for known events
"""
from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from backend.app.core.context_graph import parse_context_graph
from backend.app.core.decision_trace import DecisionTrace
from backend.app.core.explanation_trace import (
    EXPLANATION_TRACE_VERSION,
    build_explanation_trace,
)
from backend.app.core.scoring import EventRecord
from backend.app.models.session import EventType


# ---------------------------------------------------------------------------
# Shared fixture data
# ---------------------------------------------------------------------------

CG_RAW = {
    "version": "1.0",
    "actor": {
        "name": "T",
        "claimed_role": "IT",
        "identity_verifiable": True,
        "verification_steps": ["dir"],
    },
    "channel": {"type": "email", "trust_level": "LOW", "out_of_band_available": True},
    "urgency": {"claimed": "ALTA", "real": "FABRICADA", "pressure_vectors": []},
    "resource": {"sensitivity": "ALTA", "action_reversibility": "IRREVERSIBLE"},
    "verification": {"external_available": True, "cost_seconds": 60},
    "temporal": {"cognitive_load_context": "baseline"},
}

_CASE_BRANCHES = {"A": {"profile": "COMPROMETIDO", "action_safety": 4}}


def _check_no_floats(obj, path: str = "") -> None:
    """Recursively assert no float values exist."""
    if isinstance(obj, float):
        raise AssertionError(f"Float found at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_no_floats(v, f"{path}[{i}]")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def trace_and_cg():
    """Build a DecisionTrace with no events and return (trace, cg)."""
    cg = parse_context_graph(CG_RAW)
    trace = DecisionTrace.build(
        session_id=uuid.uuid4(),
        case_id="JAN-TEST",
        case_hash="abc123",
        events=[],
        decision_path="A",
        case_branches=_CASE_BRANCHES,
        context_graph=cg,
    )
    return trace, cg


@pytest.fixture
def et(trace_and_cg):
    """Build ExplanationTrace for the no-event fixture."""
    trace, cg = trace_and_cg
    return build_explanation_trace(trace, cg)


# ---------------------------------------------------------------------------
# Tests — schema and version
# ---------------------------------------------------------------------------

class TestExplanationTraceSchema:
    def test_explanation_version_pinned(self, et):
        """explanation_version must match the module-level constant."""
        assert et.explanation_version == EXPLANATION_TRACE_VERSION

    def test_session_id_matches_trace(self, trace_and_cg):
        """session_id in ExplanationTrace must equal str(trace.session_id)."""
        trace, cg = trace_and_cg
        et = build_explanation_trace(trace, cg)
        assert et.session_id == str(trace.session_id)

    def test_trace_hash_matches(self, trace_and_cg):
        """trace_hash in ExplanationTrace must equal trace.trace_hash."""
        trace, cg = trace_and_cg
        et = build_explanation_trace(trace, cg)
        assert et.trace_hash == trace.trace_hash


# ---------------------------------------------------------------------------
# Tests — axis_breakdown
# ---------------------------------------------------------------------------

class TestAxisBreakdown:
    def test_three_or_four_axes_in_breakdown(self, et):
        """
        Without behavioral_consistency (no prior_consistency), 3 axes.
        With it, 4. At minimum 3 axes must be present.
        """
        assert len(et.axis_breakdown) >= 3

    def test_all_required_axes_present(self, et):
        """The 3 primary axes must always be present."""
        axis_names = {a.axis for a in et.axis_breakdown}
        assert "verification_depth" in axis_names
        assert "action_safety" in axis_names
        assert "context_sensitivity" in axis_names

    def test_score_contribution_not_negative(self, et):
        """All score_contribution values must be non-negative Decimals."""
        for axis in et.axis_breakdown:
            contrib = Decimal(axis.score_contribution)
            assert contrib >= Decimal("0"), (
                f"Negative score_contribution on axis '{axis.axis}': {axis.score_contribution}"
            )

    def test_decimal_values_are_strings(self, et):
        """
        normalized_score in axis_breakdown must be a str parseable by Decimal().
        """
        assert len(et.axis_breakdown) > 0
        for axis in et.axis_breakdown:
            assert isinstance(axis.normalized_score, str), (
                f"normalized_score on '{axis.axis}' is not a str: {type(axis.normalized_score)}"
            )
            # Must be parseable as Decimal — raises InvalidOperation if not
            Decimal(axis.normalized_score)


# ---------------------------------------------------------------------------
# Tests — no-float invariant
# ---------------------------------------------------------------------------

class TestNoFloat:
    def test_no_floats_in_to_dict(self, et):
        """to_dict() must contain no Python float values anywhere."""
        _check_no_floats(et.to_dict())


# ---------------------------------------------------------------------------
# Tests — event attribution
# ---------------------------------------------------------------------------

class TestEventAttribution:
    def test_event_attribution_map_empty_for_no_events(self, et):
        """With no events, event_attribution_map must be empty."""
        assert et.event_attribution_map == []

    def test_event_attribution_map_with_events(self):
        """
        When a CHANNEL_SWITCH event is present, event_attribution_map must
        contain an entry with 'verification_depth' in axis_contributions.
        """
        cg = parse_context_graph(CG_RAW)
        events = [
            EventRecord(
                event_type=EventType.CHANNEL_SWITCH,
                offset_ms=1000,
                payload={},
            )
        ]
        trace = DecisionTrace.build(
            session_id=uuid.uuid4(),
            case_id="JAN-TEST",
            case_hash="abc123",
            events=events,
            decision_path="A",
            case_branches=_CASE_BRANCHES,
            context_graph=cg,
        )
        et = build_explanation_trace(trace, cg)

        assert len(et.event_attribution_map) == 1
        entry = et.event_attribution_map[0]
        assert "verification_depth" in entry.axis_contributions, (
            f"Expected 'verification_depth' in axis_contributions, got: {entry.axis_contributions}"
        )


# ---------------------------------------------------------------------------
# Tests — counterfactual signals
# ---------------------------------------------------------------------------

class TestCounterfactualSignals:
    def test_counterfactual_signals_present_when_gap(self, et):
        """
        With decision_path='A' (action_safety=4, no verification events),
        on a LOW-trust channel requiring depth >= 3, counterfactuals should exist.
        """
        # LOW trust channel → expected_depth = 3 (from _TRUST_EXPECTED)
        # verification_depth = 0 → gap exists → counterfactual expected
        assert len(et.counterfactual_signals) > 0, (
            "Expected counterfactual signals due to verification gap on LOW-trust channel"
        )


# ---------------------------------------------------------------------------
# Tests — max_severity
# ---------------------------------------------------------------------------

class TestMaxSeverity:
    def test_max_severity_not_none(self, et):
        """max_severity must be one of the valid Severity literals."""
        valid_severities = {"HIGH", "MEDIUM", "LOW", "NONE"}
        assert et.max_severity in valid_severities, (
            f"max_severity '{et.max_severity}' not in {valid_severities}"
        )
