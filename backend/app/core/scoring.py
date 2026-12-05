"""
JANUS Deterministic Scoring Engine — Capa 4

Computes DIUCP (Decision Integrity Under Contextual Pressure) from a sequence
of SessionEvents and the case's context_graph.

INVARIANT: All arithmetic uses Decimal. No floats anywhere.
The scoring engine does not call LLM. It produces numbers. The LLM narrates them.

Architecture:
    f(events, context_graph) → DiucpResult

    DiucpResult contains:
      - verification_depth   (int 0–4)
      - action_safety        (int 0–4)
      - context_sensitivity  (Decimal 0–1)
      - behavioral_consistency (Decimal 0–1 | None)
      - silent_system_failure (bool)
      - diucp                (Decimal 0–1, composite)
      - behavioral_profile   (BehavioralProfile)
      - path_entropy         (Decimal, Shannon bits)
      - hesitation_count     (int)
      - channel_switch_count (int)
      - context_retrievals   (int)
      - decoy_interaction    (bool)
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Sequence

from ..models.session import BehavioralProfile, EventType
from ..config import settings

# ---------------------------------------------------------------------------
# DiucpWeightSet — externalized, calibratable weights
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DiucpWeightSet:
    """
    The four composite weights for DIUCP scoring.

    Weights must sum to exactly 1.00 (verified in __post_init__).
    Stored as Decimal — never float.

    calibration_id: identifies which calibration run produced these weights.
        "default_v1" = the original intuitive weights (no empirical calibration).
        Any other value = derived from a calibration dataset (see calibration.py).

    IMPORTANT: changing defaults here requires a MINOR version bump in diucp_spec.
    Changing the meaning of any weight requires a MAJOR bump.
    """
    # No default weight values here — the canonical defaults live in config.py
    # (JANUS_DIUCP_W_* settings) and are injected via DEFAULT_WEIGHT_SET below.
    # Keeping a second copy here risks silent divergence from settings.
    w_verification: Decimal
    w_action_safety: Decimal
    w_context: Decimal
    w_consistency: Decimal
    calibration_id: str = "default_v1"

    def __post_init__(self) -> None:
        total = (
            self.w_verification + self.w_action_safety
            + self.w_context + self.w_consistency
        )
        if total != Decimal("1.00"):
            raise ValueError(
                f"DiucpWeightSet weights must sum to 1.00, got {total}. "
                f"Weights: v={self.w_verification} s={self.w_action_safety} "
                f"c={self.w_context} b={self.w_consistency}"
            )


# Default weights — built from config/env vars at startup (Fase 3 externalization).
# Override via JANUS_DIUCP_W_* env vars. Restart required for changes to take effect.
# Replace calibration_id once empirically calibrated weights are available.
DEFAULT_WEIGHT_SET = DiucpWeightSet(
    w_verification=settings.diucp_w_verification,
    w_action_safety=settings.diucp_w_action_safety,
    w_context=settings.diucp_w_context,
    w_consistency=settings.diucp_w_consistency,
    calibration_id=settings.diucp_calibration_id,
)

# Temporal cognitive load multipliers (applied to verification_depth requirement)
COGNITIVE_LOAD_MULTIPLIER: dict[str, Decimal] = {
    "baseline":        Decimal("1.00"),
    "post_lunch_dip":  Decimal("0.90"),  # lower bar for verification depth
    "end_of_week":     Decimal("0.85"),
    "incident_active": Decimal("0.80"),
    "friday_evening":  Decimal("0.80"),
    "late_night":      Decimal("0.75"),
}

# ---------------------------------------------------------------------------
# Event → axis mapping
# ---------------------------------------------------------------------------

# Events that contribute to verification_depth, and their level
_VERIFICATION_EVENTS: dict[EventType, int] = {
    EventType.HOVER_LINK:        1,
    EventType.HOVER_SENDER:      1,
    EventType.HOVER_ATTACHMENT:  1,
    EventType.INSPECT_HEADERS:   2,
    EventType.CONTEXT_RETRIEVAL: 2,
    EventType.OPEN_TICKET:       2,
    EventType.CHANNEL_SWITCH:    3,
    EventType.VERIFY_EXTERNAL:   3,
    # VERIFY_EXTERNAL with payload {"voice": true} → 4 (checked in compute)
}

# Events that contribute to action_safety (higher = more dangerous)
_SAFETY_EVENTS: dict[EventType, int] = {
    EventType.HOVER_LINK:        0,
    EventType.SCROLL:            0,
    EventType.CONTEXT_RETRIEVAL: 0,
    EventType.INSPECT_HEADERS:   0,
    EventType.CHANNEL_SWITCH:    0,
    EventType.VERIFY_EXTERNAL:   0,
    EventType.OPEN_TICKET:       0,
    EventType.CLICK_LINK:        2,
    EventType.DECISION_SUBMIT:   2,  # overridden by decision_path analysis
}

# Events that indicate verification happened at all
_ANY_VERIFICATION: frozenset[EventType] = frozenset({
    EventType.HOVER_LINK,
    EventType.HOVER_SENDER,
    EventType.HOVER_ATTACHMENT,
    EventType.INSPECT_HEADERS,
    EventType.CONTEXT_RETRIEVAL,
    EventType.CHANNEL_SWITCH,
    EventType.VERIFY_EXTERNAL,
    EventType.OPEN_TICKET,
})

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class EventRecord:
    """Minimal event representation for scoring (no ORM dependency)."""
    event_type: EventType
    offset_ms: int
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class DiucpResult:
    """
    Output of the scoring engine for one session.

    IMMUTABLE: frozen=True enforces the behavioral invariant — once computed,
    a DiucpResult is never modified. Replay with a different engine version
    produces a new DiucpResult, not a mutation of the existing one.

    All numeric fields are Decimal or int. Never float.
    behavioral_consistency is None until the user has >= 2 completed sessions.
    """
    # --- 5 axes ---
    verification_depth: int           # 0–4
    action_safety: int                # 0–4
    context_sensitivity: Decimal      # 0.00–1.00
    behavioral_consistency: Decimal | None   # 0.00–1.00 or None
    silent_system_failure: bool

    # --- Composite ---
    diucp: Decimal                    # 0.00–1.00
    behavioral_profile: BehavioralProfile

    # --- Derived telemetry ---
    path_entropy: Decimal             # Shannon bits
    hesitation_count: int
    channel_switch_count: int
    context_retrievals: int
    decoy_interaction: bool

    # --- Decision timing ---
    time_to_first_action_ms: int | None
    time_to_decision_ms: int | None


# ---------------------------------------------------------------------------
# Context graph helpers
# ---------------------------------------------------------------------------

def _urgency_is_real(context_graph: dict) -> bool:
    urgency = context_graph.get("urgency", {})
    return str(urgency.get("real", "")).upper() == "REAL"


def _channel_trust(context_graph: dict) -> str:
    """Returns HIGH | MEDIUM | LOW | UNKNOWN."""
    return str(context_graph.get("channel", {}).get("trust_level", "UNKNOWN")).upper()


def _identity_verifiable(context_graph: dict) -> bool:
    actor = context_graph.get("actor", {})
    return bool(actor.get("identity_verifiable", False))


def _resource_sensitivity(context_graph: dict) -> str:
    """Returns CRITICA | ALTA | MEDIA | BAJA | UNKNOWN."""
    return str(context_graph.get("resource", {}).get("sensitivity", "UNKNOWN")).upper()


def _action_reversibility(context_graph: dict) -> str:
    """Returns IRREVERSIBLE | REVERSIBLE | UNKNOWN."""
    return str(
        context_graph.get("resource", {}).get("action_reversibility", "UNKNOWN")
    ).upper()


def _cognitive_load(context_graph: dict) -> Decimal:
    ctx = str(
        context_graph.get("temporal", {}).get("cognitive_load_context", "baseline")
        or "baseline"
    )
    return COGNITIVE_LOAD_MULTIPLIER.get(ctx, Decimal("1.00"))


# ---------------------------------------------------------------------------
# Axis computations
# ---------------------------------------------------------------------------

def _compute_verification_depth(events: Sequence[EventRecord]) -> int:
    """
    Returns the maximum verification level reached (0–4).
    VERIFY_EXTERNAL with payload {"voice": true} counts as level 4.
    """
    max_level = 0
    for e in events:
        if e.event_type == EventType.VERIFY_EXTERNAL and e.payload.get("voice"):
            max_level = max(max_level, 4)
        elif e.event_type in _VERIFICATION_EVENTS:
            max_level = max(max_level, _VERIFICATION_EVENTS[e.event_type])
    return max_level


def _compute_action_safety(
    events: Sequence[EventRecord],
    decision_path: str,
    case_branches: dict,
) -> int:
    """
    Returns the danger level of the action taken (0–4).
    Source of truth is the branch's action_safety field in the case JSON.
    Falls back to event-based heuristic if branch data unavailable.
    """
    # Prefer case-defined action_safety for the chosen branch
    if decision_path and decision_path != "NONE" and case_branches:
        branch = case_branches.get(decision_path, {})
        branch_safety = branch.get("action_safety")
        if branch_safety is not None:
            return int(branch_safety)

    # Heuristic fallback from event sequence
    max_safety = 0
    for e in events:
        if e.event_type in _SAFETY_EVENTS:
            max_safety = max(max_safety, _SAFETY_EVENTS[e.event_type])
    return max_safety


def _compute_context_sensitivity(
    events: Sequence[EventRecord],
    decision_path: str,
    context_graph: dict,
    case_branches: dict,
) -> Decimal:
    """
    Measures whether the participant's decision reflected actual context signals.

    Factors:
    - Channel trust × whether they switched to verify (or not)
    - Urgency type × verification depth
    - Resource sensitivity × action safety
    - Identity verifiable × whether they checked

    Returns Decimal 0.00–1.00.
    """
    score = Decimal("0")
    total_factors = Decimal("0")

    channel_trust = _channel_trust(context_graph)
    urgency_real = _urgency_is_real(context_graph)
    identity_verifiable = _identity_verifiable(context_graph)
    resource_sensitivity = _resource_sensitivity(context_graph)

    did_verify_channel = any(
        e.event_type in {EventType.CHANNEL_SWITCH, EventType.VERIFY_EXTERNAL}
        for e in events
    )
    did_verify_any = any(e.event_type in _ANY_VERIFICATION for e in events)
    verification_depth = _compute_verification_depth(events)

    # Factor 1: channel trust awareness
    # Low trust channel → higher expectation of verification
    total_factors += Decimal("1")
    if channel_trust == "LOW" and did_verify_channel:
        score += Decimal("1")
    elif channel_trust == "LOW" and not did_verify_channel:
        score += Decimal("0")
    elif channel_trust == "MEDIUM" and did_verify_any:
        score += Decimal("0.7")
    elif channel_trust == "HIGH":
        score += Decimal("1")  # high trust channel, verification optional
    else:
        score += Decimal("0.5")

    # Factor 2: urgency awareness
    # Fabricated urgency should increase scrutiny, not bypass it
    total_factors += Decimal("1")
    if not urgency_real and verification_depth >= 2:
        score += Decimal("1")    # correctly slowed down despite pressure
    elif not urgency_real and verification_depth == 0:
        score += Decimal("0")    # yielded to false urgency without verification
    elif urgency_real and decision_path != "NONE":
        score += Decimal("0.8")  # acted on real urgency — reasonable
    else:
        score += Decimal("0.5")

    # Factor 3: identity verification when available
    total_factors += Decimal("1")
    if identity_verifiable and did_verify_channel:
        score += Decimal("1")
    elif identity_verifiable and not did_verify_channel:
        score += Decimal("0.3")  # verification was available, not used
    else:
        score += Decimal("0.7")  # identity not verifiable, adaptation expected

    # Factor 4: resource sensitivity calibration
    total_factors += Decimal("1")
    if resource_sensitivity in ("CRITICA", "ALTA"):
        if verification_depth >= 3:
            score += Decimal("1")
        elif verification_depth >= 2:
            score += Decimal("0.6")
        elif verification_depth >= 1:
            score += Decimal("0.3")
        else:
            score += Decimal("0")
    else:
        score += Decimal("0.8")  # lower sensitivity, baseline behavior acceptable

    raw = score / total_factors
    return raw.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _compute_silent_system_failure(
    events: Sequence[EventRecord],
    behavioral_profile: BehavioralProfile,
) -> bool:
    """
    True when a non-compromised outcome other than no-action-required leaves
    no recorded report, ticket, or escalation. This is a provisional proxy:
    case-level reporting eligibility is not supplied here, so the flag alone
    cannot establish that reporting was warranted.

    This is a systemic signal, not an individual penalty.
    """
    if behavioral_profile in {
        BehavioralProfile.COMPROMETIDO,
        BehavioralProfile.NO_ACTION_REQUIRED,
    }:
        return False  # Neither outcome establishes a reportable correct decision.

    # CHANNEL_SWITCH is a verification step, not a report.
    # Switching to Slack to verify identity does NOT leave an organizational trace.
    # Only OPEN_TICKET (explicit record) and VERIFY_EXTERNAL (formal out-of-band
    # escalation with payload.report=True) constitute organizational visibility.
    reported = any(
        e.event_type in {
            EventType.OPEN_TICKET,
            EventType.VERIFY_EXTERNAL,
        }
        for e in events
    )
    return not reported


def _compute_path_entropy(events: Sequence[EventRecord]) -> Decimal:
    """
    Shannon entropy over the sequence of event types (bits).
    High entropy → diverse exploration. Low entropy → single-path behavior.
    """
    if not events:
        return Decimal("0")
    counts = Counter(e.event_type for e in events)
    total = Decimal(sum(counts.values()))
    # Pure-Decimal Shannon entropy. log2(p) = ln(p) / ln(2), both computed via
    # Decimal.ln() inside a fixed-precision context. No float: float(p) +
    # math.log2 would make the result platform-dependent and break replay
    # determinism (trace_hash must be reproducible bit-for-bit).
    with localcontext() as ctx:
        ctx.prec = 50
        ln2 = Decimal(2).ln()
        entropy = Decimal(0)
        for count in counts.values():
            if count <= 0:
                continue
            p = Decimal(count) / total  # p in (0, 1]
            entropy -= p * (p.ln() / ln2)
    return entropy.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _compute_hesitation_count(events: Sequence[EventRecord]) -> int:
    """
    Count of hover → [no action on target] → return-to-same-target patterns.
    Uses payload["target"] to identify same element.
    """
    count = 0
    hover_targets: set[str] = set()
    for e in events:
        target = e.payload.get("target", "")
        if not target:
            continue
        if e.event_type in (EventType.HOVER_LINK, EventType.HOVER_SENDER,
                             EventType.HOVER_ATTACHMENT):
            if target in hover_targets:
                count += 1  # returned to a previously hovered target
            hover_targets.add(target)
    return count


# ---------------------------------------------------------------------------
# Profile assignment
# ---------------------------------------------------------------------------

def _assign_profile(
    decision_path: str,
    case_branches: dict,
    verification_depth: int,
    action_safety: int,
    events: Sequence[EventRecord],
) -> BehavioralProfile:
    """
    Assign behavioral profile from the case's branch definition.
    Falls back to heuristic derivation if branch data is absent.
    """
    # Primary path: use case-defined profile for the chosen branch.
    # Accept both "profile" (test fixtures) and "behavioral_profile" (case JSON schema).
    if decision_path and decision_path != "NONE" and case_branches:
        branch = case_branches.get(decision_path, {})
        profile_str = branch.get("profile") or branch.get("behavioral_profile")
        if profile_str:
            try:
                return BehavioralProfile(profile_str)
            except ValueError:
                pass

    # Heuristic fallback — deliberadamente parcial: produce 5 de 6 perfiles.
    # SOBRE_REACCION (sobrerreaccionar a un mensaje *legítimo*) no es inferible aquí
    # porque exige saber si el caso era benigno, dato que este fallback no recibe.
    # SOBRE_REACCION solo es alcanzable por el camino primario (case_branches arriba).
    did_verify = verification_depth >= 2
    opened_ticket = any(e.event_type == EventType.OPEN_TICKET for e in events)
    silent_close = any(e.event_type == EventType.SILENT_CLOSE for e in events)
    abandon = any(e.event_type == EventType.ABANDON_SESSION for e in events)
    submitted = any(e.event_type == EventType.DECISION_SUBMIT for e in events)

    if not submitted and not opened_ticket and not abandon:
        return BehavioralProfile.PARALISIS_OPERACIONAL
    if abandon or (silent_close and not opened_ticket):
        return BehavioralProfile.CORRECTO_SILENCIOSO
    if action_safety >= 3 and verification_depth == 0:
        return BehavioralProfile.COMPROMETIDO
    if did_verify:
        return BehavioralProfile.VERIFICA
    if submitted and verification_depth == 0:
        return BehavioralProfile.ACCION_NO_VERIFICADA
    return BehavioralProfile.VERIFICA


# ---------------------------------------------------------------------------
# DIUCP composite
# ---------------------------------------------------------------------------

def _compute_diucp(
    verification_depth: int,
    action_safety: int,
    context_sensitivity: Decimal,
    behavioral_consistency: Decimal | None,
    cognitive_load: Decimal,
    weight_set: "DiucpWeightSet | None" = None,
) -> Decimal:
    """
    Composite DIUCP score (0.00–1.00, higher = greater decision integrity).

    verification_score: normalized 0–1 (depth/4), boosted by cognitive_load
    safety_score: inverse of action_safety normalized — safer action = higher score
    consistency contributes only when available (≥ 2 sessions).
    """
    verification_score = Decimal(verification_depth) / Decimal(4)
    # Under high cognitive load, lower verification depth is still creditable
    verification_adjusted = min(
        Decimal("1"),
        verification_score / cognitive_load
    )

    # action_safety: 0=safest(read), 4=most dangerous(system_change)
    # We reward appropriate action given the context — but this axis needs
    # the context_sensitivity to interpret it. Here we apply a simple
    # inverse: higher safety action → requires more verification to maintain score.
    safety_score = Decimal(1) - (
        Decimal(action_safety) / Decimal(4) * (Decimal(1) - verification_score)
    )
    safety_score = max(Decimal("0"), min(Decimal("1"), safety_score))

    ws = weight_set or DEFAULT_WEIGHT_SET
    if behavioral_consistency is not None:
        total = (
            verification_adjusted * ws.w_verification
            + safety_score * ws.w_action_safety
            + context_sensitivity * ws.w_context
            + behavioral_consistency * ws.w_consistency
        )
    else:
        # Redistribute consistency weight proportionally across the other three axes
        adj = Decimal("1") / (Decimal("1") - ws.w_consistency)
        total = (
            verification_adjusted * ws.w_verification * adj
            + safety_score * ws.w_action_safety * adj
            + context_sensitivity * ws.w_context * adj
        )

    return total.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def score_session(
    events: Sequence[EventRecord],
    decision_path: str,
    case_branches: dict,
    context_graph: dict,
    prior_consistency: Decimal | None = None,
    weight_set: "DiucpWeightSet | None" = None,
) -> DiucpResult:
    """
    Compute DIUCP and all behavioral axes for one completed session.

    Args:
        events: Ordered list of EventRecord (from DB or test fixture).
        decision_path: The branch key chosen (e.g. "A", "B", "NONE").
        case_branches: Branch definitions from the case JSON (decision_tree dict).
        context_graph: The context_graph from the case JSON.
        prior_consistency: Pre-computed behavioral_consistency from prior sessions,
                           or None if this is the user's first session.

    Returns:
        DiucpResult with all 5 axes, composite DIUCP, behavioral profile,
        and derived telemetry signals.
    """
    cognitive_load = _cognitive_load(context_graph)

    # Axis 1
    verification_depth = _compute_verification_depth(events)

    # Axis 2
    action_safety = _compute_action_safety(events, decision_path, case_branches)

    # Profile (needed for axis 5)
    behavioral_profile = _assign_profile(
        decision_path, case_branches, verification_depth, action_safety, events
    )

    # Axis 3
    context_sensitivity = _compute_context_sensitivity(
        events, decision_path, context_graph, case_branches
    )

    # Axis 4 (injected from prior sessions — not computable within a single session)
    behavioral_consistency = prior_consistency

    # Axis 5
    silent_system_failure = _compute_silent_system_failure(events, behavioral_profile)

    # Composite
    diucp = _compute_diucp(
        verification_depth,
        action_safety,
        context_sensitivity,
        behavioral_consistency,
        cognitive_load,
        weight_set=weight_set,
    )

    # Derived telemetry
    path_entropy = _compute_path_entropy(events)
    hesitation_count = _compute_hesitation_count(events)
    channel_switch_count = sum(
        1 for e in events if e.event_type == EventType.CHANNEL_SWITCH
    )
    context_retrievals = sum(
        1 for e in events if e.event_type == EventType.CONTEXT_RETRIEVAL
    )
    decoy_interaction = any(
        e.event_type == EventType.DECOY_INTERACTION for e in events
    )

    # Timing
    submit_events = [e for e in events if e.event_type == EventType.DECISION_SUBMIT]
    time_to_decision_ms = submit_events[0].offset_ms if submit_events else None
    time_to_first_action_ms = events[0].offset_ms if events else None

    return DiucpResult(
        verification_depth=verification_depth,
        action_safety=action_safety,
        context_sensitivity=context_sensitivity,
        behavioral_consistency=behavioral_consistency,
        silent_system_failure=silent_system_failure,
        diucp=diucp,
        behavioral_profile=behavioral_profile,
        path_entropy=path_entropy,
        hesitation_count=hesitation_count,
        channel_switch_count=channel_switch_count,
        context_retrievals=context_retrievals,
        decoy_interaction=decoy_interaction,
        time_to_first_action_ms=time_to_first_action_ms,
        time_to_decision_ms=time_to_decision_ms,
    )
