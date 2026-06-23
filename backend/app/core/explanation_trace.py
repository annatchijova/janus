"""
ExplanationTrace — structured, versionable, forensic-grade explanation.

This is what converts a numeric DIUCP score into a defensible, auditable
analysis. Unlike the runtime narrative in explanation.py (which produces
bilingual prose for the report endpoint), ExplanationTrace produces:

  1. axis_breakdown: per-axis score contributions with weights and observed values
  2. event_attribution_map: which events caused which axis movements
  3. counterfactual_signals: alternative behaviors that would have changed the score

Key properties:
  - Fully deterministic: identical inputs → identical output, always.
  - No LLM, no randomness, no external state.
  - explanation_version is pinned so schema changes are auditable.
  - All Decimal values are strings (no-float invariant).
  - Consumed by the replay endpoint and the report endpoint (structured layer).

Architecture:
    build_explanation_trace(trace, context_graph) → ExplanationTrace
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from .context_graph import ContextGraph
from .decision_trace import DecisionTrace
from .scoring import (
    DEFAULT_WEIGHT_SET,
    COGNITIVE_LOAD_MULTIPLIER,
    DiucpWeightSet,
    EventType,
)

EXPLANATION_TRACE_VERSION = "1.0.0"

Severity = Literal["HIGH", "MEDIUM", "LOW", "NONE"]

_SEVERITY_ORDER = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "NONE": 0}

# ---------------------------------------------------------------------------
# Event → axis attribution table
# ---------------------------------------------------------------------------

_EVENT_AXIS_MAP: dict[EventType, list[str]] = {
    EventType.HOVER_LINK:        ["verification_depth"],
    EventType.HOVER_SENDER:      ["verification_depth"],
    EventType.HOVER_ATTACHMENT:  ["verification_depth"],
    EventType.INSPECT_HEADERS:   ["verification_depth", "context_sensitivity"],
    EventType.CONTEXT_RETRIEVAL: ["verification_depth", "context_sensitivity"],
    EventType.OPEN_TICKET:       ["verification_depth", "silent_system_failure"],
    EventType.CHANNEL_SWITCH:    ["verification_depth", "context_sensitivity"],
    EventType.VERIFY_EXTERNAL:   ["verification_depth", "context_sensitivity"],
    EventType.CLICK_LINK:        ["action_safety"],
    EventType.DECISION_SUBMIT:   ["action_safety"],
    EventType.DECOY_INTERACTION: ["decoy_interaction"],
    EventType.ABANDON_SESSION:   ["behavioral_profile"],
    EventType.SILENT_CLOSE:      ["behavioral_profile", "silent_system_failure"],
    EventType.SCROLL:            [],
    EventType.DECISION_CHANGE:   ["behavioral_profile"],
    EventType.HOVER_LINK:        ["verification_depth"],
}

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CounterfactualSignal:
    """
    What alternative behavior would have changed one axis's score.

    diucp_delta: estimated change to composite DIUCP if this action had occurred.
    Positive = would improve score. Decimal as string.
    """
    axis: str
    signal_key: str         # e.g. "ADD_CHANNEL_SWITCH_LEVEL_3"
    description_es: str
    description_en: str
    would_reach_value: str  # e.g. "3" (verification_depth) or "≥ 0.75" (context_sensitivity)
    diucp_delta: str        # Decimal as string (signed)


@dataclass(frozen=True)
class AxisBreakdown:
    """
    One axis's contribution to the composite DIUCP score.

    normalized_score: axis value linearly mapped to [0, 1].
    score_contribution: normalized_score * weight (this axis's share of the composite).
    All numeric values are strings (no-float invariant).
    """
    axis: str
    observed_value: str      # what was actually measured
    expected_value: str      # what the context demanded
    normalized_score: str    # Decimal 0-1
    weight: str              # Decimal, this axis's weight in composite
    score_contribution: str  # Decimal, normalized_score * weight
    finding_key: str
    severity: Severity
    contributing_event_indices: list[int]
    counterfactual: list[CounterfactualSignal]


@dataclass(frozen=True)
class EventAttributionEntry:
    """Which axes a single event contributed to (event → axis attribution)."""
    event_index: int
    event_type: str      # EventType.value
    offset_ms: int
    axis_contributions: list[str]   # axis names this event influenced


@dataclass(frozen=True)
class ExplanationTrace:
    """
    Forensic-grade structured explanation for one session.

    explanation_version: schema version — bump when axis_breakdown shape changes.
    trace_hash: same as DecisionTrace.trace_hash — links to the audit trail.
    """
    explanation_version: str
    session_id: str
    trace_hash: str
    diucp: str               # Decimal as string
    behavioral_profile: str
    max_severity: Severity

    axis_breakdown: list[AxisBreakdown]
    event_attribution_map: list[EventAttributionEntry]
    counterfactual_signals: list[CounterfactualSignal]  # cross-axis, highest delta first

    def to_dict(self) -> dict:
        """Serializable representation. No floats anywhere."""
        return {
            "explanation_version": self.explanation_version,
            "session_id": self.session_id,
            "trace_hash": self.trace_hash,
            "diucp": self.diucp,
            "behavioral_profile": self.behavioral_profile,
            "max_severity": self.max_severity,
            "axis_breakdown": [
                {
                    "axis": a.axis,
                    "observed_value": a.observed_value,
                    "expected_value": a.expected_value,
                    "normalized_score": a.normalized_score,
                    "weight": a.weight,
                    "score_contribution": a.score_contribution,
                    "finding_key": a.finding_key,
                    "severity": a.severity,
                    "contributing_event_indices": a.contributing_event_indices,
                    "counterfactual": [
                        {
                            "axis": c.axis,
                            "signal_key": c.signal_key,
                            "description_es": c.description_es,
                            "description_en": c.description_en,
                            "would_reach_value": c.would_reach_value,
                            "diucp_delta": c.diucp_delta,
                        }
                        for c in a.counterfactual
                    ],
                }
                for a in self.axis_breakdown
            ],
            "event_attribution_map": [
                {
                    "event_index": e.event_index,
                    "event_type": e.event_type,
                    "offset_ms": e.offset_ms,
                    "axis_contributions": e.axis_contributions,
                }
                for e in self.event_attribution_map
            ],
            "counterfactual_signals": [
                {
                    "axis": c.axis,
                    "signal_key": c.signal_key,
                    "description_es": c.description_es,
                    "description_en": c.description_en,
                    "would_reach_value": c.would_reach_value,
                    "diucp_delta": c.diucp_delta,
                }
                for c in self.counterfactual_signals
            ],
        }


# ---------------------------------------------------------------------------
# Internal — axis normalization (mirrors scoring.py formulas)
# ---------------------------------------------------------------------------

def _cognitive_load_factor(cg: ContextGraph) -> Decimal:
    ctx = cg.temporal.cognitive_load_context or "baseline"
    return COGNITIVE_LOAD_MULTIPLIER.get(ctx, Decimal("1.00"))


def _normalize_verification(depth: int, cognitive_load: Decimal) -> Decimal:
    raw = Decimal(depth) / Decimal(4)
    return min(Decimal("1"), raw / cognitive_load).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )


def _normalize_action_safety(action_safety: int, verification_depth: int) -> Decimal:
    """
    Higher normalized score = safer action. Mirrors scoring._compute_diucp.
    """
    raw = Decimal(1) - (
        Decimal(action_safety) / Decimal(4)
        * (Decimal(1) - Decimal(verification_depth) / Decimal(4))
    )
    return max(Decimal("0"), min(Decimal("1"), raw)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )


# ---------------------------------------------------------------------------
# Internal — severity
# ---------------------------------------------------------------------------

def _sev_verification(observed: int, expected: int) -> Severity:
    gap = expected - observed
    if gap <= 0:
        return "NONE"
    if gap == 1:
        return "LOW"
    if gap == 2:
        return "MEDIUM"
    return "HIGH"


def _sev_action_safety(normalized: Decimal) -> Severity:
    if normalized >= Decimal("0.80"):
        return "NONE"
    if normalized >= Decimal("0.60"):
        return "LOW"
    if normalized >= Decimal("0.40"):
        return "MEDIUM"
    return "HIGH"


def _sev_scalar(value: Decimal) -> Severity:
    if value >= Decimal("0.75"):
        return "NONE"
    if value >= Decimal("0.50"):
        return "LOW"
    if value >= Decimal("0.25"):
        return "MEDIUM"
    return "HIGH"


# ---------------------------------------------------------------------------
# Internal — finding keys (mirror explanation.py)
# ---------------------------------------------------------------------------

def _verification_finding_key(observed: int, expected: int) -> str:
    return "VERIFICATION_ADEQUATE" if observed >= expected else "VERIFICATION_BELOW_EXPECTATION"


def _safety_finding_key(action_safety: int, verification_depth: int) -> str:
    if action_safety >= 3 and verification_depth < 2:
        return "DANGEROUS_ACTION_WITHOUT_VERIFICATION"
    if action_safety >= 3 and verification_depth >= 2:
        return "DANGEROUS_ACTION_WITH_VERIFICATION"
    if action_safety == 2 and verification_depth == 0:
        return "ELEVATED_ACTION_WITHOUT_VERIFICATION"
    return "ACTION_SAFETY_ADEQUATE"


def _cs_finding_key(cs: Decimal) -> str:
    if cs >= Decimal("0.75"):
        return "CONTEXT_SENSITIVITY_HIGH"
    if cs >= Decimal("0.50"):
        return "CONTEXT_SENSITIVITY_PARTIAL"
    if cs >= Decimal("0.25"):
        return "CONTEXT_SENSITIVITY_LOW"
    return "CONTEXT_SENSITIVITY_VERY_LOW"


# ---------------------------------------------------------------------------
# Internal — expected depth (mirrors explanation.py)
# ---------------------------------------------------------------------------

_SENSITIVITY_EXPECTED: dict[str, int] = {
    "CRITICA": 3, "ALTA": 2, "MEDIA": 1, "BAJA": 0,
}
_TRUST_EXPECTED: dict[str, int] = {
    "LOW": 3, "MEDIUM": 2, "HIGH": 1,
}


def _expected_depth(cg: ContextGraph) -> int:
    return max(
        _SENSITIVITY_EXPECTED.get(cg.resource_sensitivity, 0),
        _TRUST_EXPECTED.get(cg.channel_trust, 0),
    )


# ---------------------------------------------------------------------------
# Internal — counterfactual generators
# ---------------------------------------------------------------------------

def _cf_verification(
    depth: int,
    expected_depth: int,
    cognitive_load: Decimal,
    weight: Decimal,
) -> CounterfactualSignal | None:
    if depth >= expected_depth:
        return None
    new_norm = _normalize_verification(expected_depth, cognitive_load)
    old_norm = _normalize_verification(depth, cognitive_load)
    delta = ((new_norm - old_norm) * weight).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    _action_map: dict[int, tuple[str, str]] = {
        1: ("hover_link o hover_sender", "hover_link or hover_sender"),
        2: ("context_retrieval o inspect_headers", "context_retrieval or inspect_headers"),
        3: ("channel_switch o verify_external", "channel_switch or verify_external"),
        4: ("verify_external con voz", "verify_external with voice"),
    }
    act_es, act_en = _action_map.get(expected_depth, ("verificación adicional", "additional verification"))
    return CounterfactualSignal(
        axis="verification_depth",
        signal_key=f"ADD_VERIFICATION_TO_LEVEL_{expected_depth}",
        description_es=(
            f"Si el participante hubiera realizado {act_es}, "
            f"la profundidad de verificación habría alcanzado el nivel {expected_depth}."
        ),
        description_en=(
            f"If the participant had performed {act_en}, "
            f"verification depth would have reached level {expected_depth}."
        ),
        would_reach_value=str(expected_depth),
        diucp_delta=str(delta),
    )


def _cf_action_safety(
    action_safety: int,
    verification_depth: int,
    weight: Decimal,
) -> CounterfactualSignal | None:
    """
    Counterfactual: what if the participant had verified to level 2 before acting?
    Only relevant when action_safety >= 3 and verification was insufficient.
    """
    if action_safety < 3 or verification_depth >= 2:
        return None
    new_norm = _normalize_action_safety(action_safety, 2)
    old_norm = _normalize_action_safety(action_safety, verification_depth)
    delta = ((new_norm - old_norm) * weight).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return CounterfactualSignal(
        axis="action_safety",
        signal_key="ADD_INTERNAL_VERIFICATION_BEFORE_ACTION",
        description_es=(
            "Si el participante hubiera realizado verificación interna (nivel 2) "
            "antes de ejecutar la acción de alto impacto, el score de seguridad "
            "de la acción habría mejorado."
        ),
        description_en=(
            "If the participant had performed internal verification (level 2) "
            "before executing the high-impact action, the action safety score "
            "would have improved."
        ),
        would_reach_value="2",
        diucp_delta=str(delta),
    )


def _cf_context_sensitivity(
    cs: Decimal,
    cg: ContextGraph,
    weight: Decimal,
) -> CounterfactualSignal | None:
    if cs >= Decimal("0.75"):
        return None
    # Conservative estimate: partial improvement (50% of gap to 0.75)
    delta = ((Decimal("0.75") - cs) * weight * Decimal("0.5")).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    return CounterfactualSignal(
        axis="context_sensitivity",
        signal_key="CHANNEL_SWITCH_PLUS_IDENTITY_CHECK",
        description_es=(
            f"El canal presenta confianza {cg.channel_trust.lower()} con urgencia "
            f"{'fabricada' if not cg.urgency_is_real else 'real'}. "
            "Cambiar de canal para verificar identidad habría aumentado la sensibilidad contextual."
        ),
        description_en=(
            f"The channel has {cg.channel_trust.lower()} trust with "
            f"{'fabricated' if not cg.urgency_is_real else 'real'} urgency. "
            "Switching channels to verify identity would have raised context sensitivity."
        ),
        would_reach_value="≥ 0.75",
        diucp_delta=str(delta),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_explanation_trace(
    trace: DecisionTrace,
    context_graph: ContextGraph,
    weight_set: DiucpWeightSet | None = None,
) -> ExplanationTrace:
    """
    Build a structured ExplanationTrace from a DecisionTrace.

    Deterministic: identical inputs → identical output.
    No LLM. No randomness. No external state.

    Args:
        trace: DecisionTrace with axis_values already computed.
        context_graph: Validated ContextGraph for the case.
        weight_set: Calibrated weights, or None → DEFAULT_WEIGHT_SET.

    Returns:
        ExplanationTrace with per-axis breakdown, event attribution map,
        and counterfactual signals.
    """
    ws = weight_set or DEFAULT_WEIGHT_SET
    av = trace.axis_values

    cognitive_load = _cognitive_load_factor(context_graph)
    depth = av.verification_depth
    action_safety = av.action_safety
    cs = av.context_sensitivity
    bc = av.behavioral_consistency
    expected_depth = _expected_depth(context_graph)

    # Normalized scores
    v_norm = _normalize_verification(depth, cognitive_load)
    s_norm = _normalize_action_safety(action_safety, depth)

    # Score contributions
    _q = lambda x: x.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    v_contrib = _q(v_norm * ws.w_verification)
    s_contrib = _q(s_norm * ws.w_action_safety)
    c_contrib = _q(cs * ws.w_context)

    # Event indices by axis
    _VERIFICATION_TYPES = {
        EventType.HOVER_LINK, EventType.HOVER_SENDER, EventType.HOVER_ATTACHMENT,
        EventType.INSPECT_HEADERS, EventType.CONTEXT_RETRIEVAL, EventType.OPEN_TICKET,
        EventType.CHANNEL_SWITCH, EventType.VERIFY_EXTERNAL,
    }
    _CS_TYPES = {
        EventType.CHANNEL_SWITCH, EventType.VERIFY_EXTERNAL,
        EventType.CONTEXT_RETRIEVAL, EventType.INSPECT_HEADERS,
    }
    v_indices = [i for i, e in enumerate(trace.events) if e.event_type in _VERIFICATION_TYPES]
    cs_indices = [i for i, e in enumerate(trace.events) if e.event_type in _CS_TYPES]

    # Severities
    sev_v = _sev_verification(depth, expected_depth)
    sev_s = _sev_action_safety(s_norm)
    sev_c = _sev_scalar(cs)

    # Counterfactuals
    cf_v = _cf_verification(depth, expected_depth, cognitive_load, ws.w_verification)
    cf_s = _cf_action_safety(action_safety, depth, ws.w_action_safety)
    cf_c = _cf_context_sensitivity(cs, context_graph, ws.w_context)

    axis_breakdown: list[AxisBreakdown] = [
        AxisBreakdown(
            axis="verification_depth",
            observed_value=str(depth),
            expected_value=str(expected_depth),
            normalized_score=str(v_norm),
            weight=str(ws.w_verification),
            score_contribution=str(v_contrib),
            finding_key=_verification_finding_key(depth, expected_depth),
            severity=sev_v,
            contributing_event_indices=v_indices,
            counterfactual=[cf_v] if cf_v else [],
        ),
        AxisBreakdown(
            axis="action_safety",
            observed_value=str(action_safety),
            expected_value="0-2",
            normalized_score=str(s_norm),
            weight=str(ws.w_action_safety),
            score_contribution=str(s_contrib),
            finding_key=_safety_finding_key(action_safety, depth),
            severity=sev_s,
            contributing_event_indices=[],
            counterfactual=[cf_s] if cf_s else [],
        ),
        AxisBreakdown(
            axis="context_sensitivity",
            observed_value=str(cs),
            expected_value="≥ 0.75",
            normalized_score=str(cs),
            weight=str(ws.w_context),
            score_contribution=str(c_contrib),
            finding_key=_cs_finding_key(cs),
            severity=sev_c,
            contributing_event_indices=cs_indices,
            counterfactual=[cf_c] if cf_c else [],
        ),
    ]

    if bc is not None:
        bc_contrib = _q(bc * ws.w_consistency)
        sev_bc = _sev_scalar(bc)
        axis_breakdown.append(AxisBreakdown(
            axis="behavioral_consistency",
            observed_value=str(bc),
            expected_value="≥ 0.75",
            normalized_score=str(bc),
            weight=str(ws.w_consistency),
            score_contribution=str(bc_contrib),
            finding_key="CONSISTENCY_HIGH" if bc >= Decimal("0.75") else "CONSISTENCY_LOW",
            severity=sev_bc,
            contributing_event_indices=[],
            counterfactual=[],
        ))

    # Event attribution map
    event_attribution_map = [
        EventAttributionEntry(
            event_index=i,
            event_type=e.event_type.value,
            offset_ms=e.offset_ms,
            axis_contributions=list(_EVENT_AXIS_MAP.get(e.event_type, [])),
        )
        for i, e in enumerate(trace.events)
    ]

    # Cross-axis counterfactuals, sorted by absolute impact (highest first)
    all_cfs = [cf for cf in [cf_v, cf_s, cf_c] if cf is not None]
    all_cfs.sort(key=lambda c: abs(Decimal(c.diucp_delta)), reverse=True)

    # Max severity across all axes
    max_severity: Severity = max(
        (a.severity for a in axis_breakdown),
        key=lambda s: _SEVERITY_ORDER[s],
        default="NONE",
    )

    return ExplanationTrace(
        explanation_version=EXPLANATION_TRACE_VERSION,
        session_id=str(trace.session_id),
        trace_hash=trace.trace_hash,
        diucp=str(av.diucp),
        behavioral_profile=av.behavioral_profile.value,
        max_severity=max_severity,
        axis_breakdown=axis_breakdown,
        event_attribution_map=event_attribution_map,
        counterfactual_signals=all_cfs,
    )
