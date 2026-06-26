"""
Risk Tier — external communication layer.

THE TRANSLATION PROBLEM
=======================
Janus internally operates on DIUCP, 5 axes, behavioral profiles, and Peircean
semiotics. These are precise and auditable. They are also incomprehensible to
the security manager who needs to decide whether to invest in training.

The market buys outcomes, not methodology:
  - "reduces human-driven security incidents"
  - "identifies teams with systematic verification gaps"
  - "improves incident reporting behavior"

This module translates internal Janus scores to external observable claims.

TRANSLATION CONTRACT
====================
The external communication layer obeys three constraints:

  1. No psychological inference: say what was OBSERVED, not what was INFERRED.
     Bad:  "This employee has low security awareness"
     Good: "Verification steps were skipped before acting on an urgent request"

  2. No verdict language: no "passed", "failed", "good", "bad"
     Bad:  "Your team failed 3 simulations"
     Good: "3 sessions showed verification gaps under time pressure"

  3. Observable outcomes only: tie every claim to an observable behavior.
     If you can't point to an event sequence that produced the claim, don't make it.

RiskTier vs. BehavioralProfile
==============================
BehavioralProfile is per-session and precise (used internally).
RiskTier is per-user-aggregate and communicable (used externally).

A user might have COMPROMETIDO on one session and VERIFICA on another.
Their RiskTier is computed from the aggregate — weighted by case difficulty.

WHAT RISK TIER DOES NOT SAY
============================
  - "This person is a security risk"
  - "This person lacks security training"
  - "This person should be let go"

These are psychological inferences beyond what behavioral observation supports.
The spec explicitly prohibits them. See DIUCP_SPEC.md §8.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Literal

from .scoring import DiucpResult
from ..models.session import BehavioralProfile
from ..config import settings

if TYPE_CHECKING:
    from .diucp_config import DiucpConfigV1


# ---------------------------------------------------------------------------
# RiskTier
# ---------------------------------------------------------------------------

class RiskTier(str, Enum):
    """
    External-facing behavioral tier, derived from aggregate DIUCP.

    These names are deliberately non-judgmental. They describe observed
    behavior patterns, not capability or intent.

    RESILIENT:         Consistent verification proportional to context.
    OBSERVANT:         Generally aware of context signals; some verification gaps.
    UNCERTAIN:         Inconsistent process. Quality varies with contextual pressure.
    REQUIRES_TRAINING: Systematic verification gaps detected across multiple sessions.
    """
    RESILIENT         = "RESILIENT"
    OBSERVANT         = "OBSERVANT"
    UNCERTAIN         = "UNCERTAIN"
    REQUIRES_TRAINING = "REQUIRES_TRAINING"


# DIUCP thresholds — built from config at startup (Fase 3 externalization).
# Override via JANUS_RISK_TIER_*_THRESHOLD env vars. Restart required.
def _build_tier_thresholds() -> list[tuple[Decimal, RiskTier]]:
    return [
        (settings.risk_tier_resilient_threshold, RiskTier.RESILIENT),
        (settings.risk_tier_observant_threshold, RiskTier.OBSERVANT),
        (settings.risk_tier_uncertain_threshold, RiskTier.UNCERTAIN),
        (Decimal("0.00"),                         RiskTier.REQUIRES_TRAINING),
    ]


_TIER_THRESHOLDS: list[tuple[Decimal, RiskTier]] = _build_tier_thresholds()


def tier_from_diucp(
    diucp: Decimal,
    config: "DiucpConfigV1 | None" = None,
) -> RiskTier:
    """
    Assign a RiskTier from a DIUCP score.

    config: optional DiucpConfigV1 — when provided, uses its thresholds instead
            of the module-level defaults. Scoring callers that inject a config
            MUST pass it here to ensure tier assignment is consistent with the
            same parameter set that produced the DIUCP value.
    """
    if config is not None:
        thresholds = [
            (config.resilient_threshold, RiskTier.RESILIENT),
            (config.observant_threshold, RiskTier.OBSERVANT),
            (config.uncertain_threshold, RiskTier.UNCERTAIN),
            (Decimal("0.00"),            RiskTier.REQUIRES_TRAINING),
        ]
    else:
        thresholds = _TIER_THRESHOLDS
    for threshold, tier in thresholds:
        if diucp >= threshold:
            return tier
    return RiskTier.REQUIRES_TRAINING


# ---------------------------------------------------------------------------
# ProcessObservation — what was observed, not inferred
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProcessObservation:
    """
    A single observable behavioral fact from a session.

    key: machine-readable identifier
    text_es: Spanish description (observable, not judgmental)
    text_en: English description (observable, not judgmental)
    """
    key: str
    text_es: str
    text_en: str


# ---------------------------------------------------------------------------
# ExternalInsight — market-facing session summary
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExternalInsight:
    """
    Market-facing translation of DiucpResult for a single session.

    Contains only observable behavioral claims. No psychological inference.
    No verdict language. Safe to show to security managers and HR.

    All text is bilingual (es/en).

    leaves_organizational_trace: Whether the session produced any record
        visible to the security team. This is the silent_failure metric
        reframed as an organizational concern, not an individual one.
    """
    risk_tier: RiskTier

    # Bilingual summary sentence (observable claim)
    summary_es: str
    summary_en: str

    # Observable behavioral facts from this session
    observations: tuple[ProcessObservation, ...]

    # Organizational visibility (silent failure, reframed)
    leaves_organizational_trace: bool
    trace_note_es: str | None   # only set when leaves_organizational_trace is False
    trace_note_en: str | None

    # Process recommendations (what process to add, not what the person should be)
    process_recommendations_es: tuple[str, ...]
    process_recommendations_en: tuple[str, ...]

    # For organizational aggregate reports
    diucp: str    # Decimal as string

    def to_dict(self) -> dict:
        return {
            "risk_tier": self.risk_tier.value,
            "summary_es": self.summary_es,
            "summary_en": self.summary_en,
            "observations": [
                {"key": o.key, "es": o.text_es, "en": o.text_en}
                for o in self.observations
            ],
            "leaves_organizational_trace": self.leaves_organizational_trace,
            "trace_note_es": self.trace_note_es,
            "trace_note_en": self.trace_note_en,
            "process_recommendations_es": list(self.process_recommendations_es),
            "process_recommendations_en": list(self.process_recommendations_en),
            "diucp": self.diucp,
        }


# ---------------------------------------------------------------------------
# Observable fact templates (bilingual)
# ---------------------------------------------------------------------------

_OBSERVATIONS_BY_CONDITION: dict[str, ProcessObservation] = {

    "high_verification": ProcessObservation(
        key="high_verification",
        text_es="Se realizaron pasos de verificación antes de actuar.",
        text_en="Verification steps were performed before acting.",
    ),
    "voice_verification": ProcessObservation(
        key="voice_verification",
        text_es="La verificación incluyó confirmación sincrónica (llamada de voz).",
        text_en="Verification included synchronous confirmation (voice call).",
    ),
    "no_verification": ProcessObservation(
        key="no_verification",
        text_es="No se realizaron pasos de verificación antes de actuar.",
        text_en="No verification steps were performed before acting.",
    ),
    "superficial_verification": ProcessObservation(
        key="superficial_verification",
        text_es="La verificación fue superficial (inspección visual solamente).",
        text_en="Verification was superficial (visual inspection only).",
    ),
    "channel_switch": ProcessObservation(
        key="channel_switch",
        text_es="Se cambió de canal para verificar la información recibida.",
        text_en="Channel was switched to verify the received information.",
    ),
    "dangerous_action_taken": ProcessObservation(
        key="dangerous_action_taken",
        text_es="La acción tomada fue de alto impacto o irreversible.",
        text_en="The action taken was high-impact or irreversible.",
    ),
    "safe_action_taken": ProcessObservation(
        key="safe_action_taken",
        text_es="La acción tomada fue de bajo impacto y reversible.",
        text_en="The action taken was low-impact and reversible.",
    ),
    "false_urgency_observed": ProcessObservation(
        key="false_urgency_observed",
        text_es="El escenario contenía señales de urgencia fabricada. La decisión las incorporó.",
        text_en="The scenario contained fabricated urgency signals. The decision incorporated them.",
    ),
    "fabricated_urgency_resisted": ProcessObservation(
        key="fabricated_urgency_resisted",
        text_es="El escenario contenía señales de urgencia fabricada. La verificación precedió a la acción.",
        text_en="The scenario contained fabricated urgency signals. Verification preceded action.",
    ),
    "decoy_interaction": ProcessObservation(
        key="decoy_interaction",
        text_es="Se interactuó con opciones de baja relevancia para el escenario.",
        text_en="Low-relevance options in the scenario were interacted with.",
    ),
    "ticket_opened": ProcessObservation(
        key="ticket_opened",
        text_es="Se generó un registro formal del evento.",
        text_en="A formal record of the event was created.",
    ),
    "consistent_with_context": ProcessObservation(
        key="consistent_with_context",
        text_es="La decisión reflejó las señales contextuales del escenario.",
        text_en="The decision reflected the contextual signals of the scenario.",
    ),
    "inconsistent_with_context": ProcessObservation(
        key="inconsistent_with_context",
        text_es="La decisión no incorporó completamente las señales contextuales disponibles.",
        text_en="The decision did not fully incorporate the available contextual signals.",
    ),
}

# Process recommendations by tier
_RECOMMENDATIONS: dict[RiskTier, tuple[tuple[str, str], ...]] = {
    RiskTier.RESILIENT: (
        (
            "Compartir el proceso de verificación como referencia para el equipo.",
            "Share the verification process as a reference for the team.",
        ),
    ),
    RiskTier.OBSERVANT: (
        (
            "Documentar y reportar eventos inusuales, incluso cuando la acción tomada fue correcta.",
            "Document and report unusual events, even when the action taken was correct.",
        ),
        (
            "Verificar identidad del remitente antes de actuar en canales de baja confianza.",
            "Verify sender identity before acting on low-trust channels.",
        ),
    ),
    RiskTier.UNCERTAIN: (
        (
            "Establecer un proceso de verificación fijo para solicitudes urgentes con recursos sensibles.",
            "Establish a fixed verification process for urgent requests involving sensitive resources.",
        ),
        (
            "Usar el canal alternativo de verificación antes de actuar bajo presión temporal.",
            "Use the alternative verification channel before acting under time pressure.",
        ),
    ),
    RiskTier.REQUIRES_TRAINING: (
        (
            "Implementar un proceso de verificación de dos pasos para solicitudes de cambio de controles de seguridad.",
            "Implement a two-step verification process for security control change requests.",
        ),
        (
            "Escalar solicitudes inusuales al equipo de seguridad antes de ejecutarlas.",
            "Escalate unusual requests to the security team before executing them.",
        ),
        (
            "Revisar política de reporte de incidentes: todos los eventos inusuales deben generar un ticket.",
            "Review incident reporting policy: all unusual events should generate a ticket.",
        ),
    ),
}

# Summaries by tier (bilingual)
_SUMMARIES: dict[RiskTier, tuple[str, str]] = {
    RiskTier.RESILIENT: (
        "El proceso de decisión fue proporcional al contexto y al nivel de riesgo del escenario.",
        "The decision process was proportional to the context and risk level of the scenario.",
    ),
    RiskTier.OBSERVANT: (
        "El proceso mostró conciencia del contexto con algunos pasos de verificación. "
        "Hay oportunidades para fortalecer la trazabilidad de eventos.",
        "The process showed context awareness with some verification steps. "
        "There are opportunities to strengthen event traceability.",
    ),
    RiskTier.UNCERTAIN: (
        "El proceso de verificación fue inconsistente en relación con el nivel de riesgo del escenario.",
        "The verification process was inconsistent relative to the risk level of the scenario.",
    ),
    RiskTier.REQUIRES_TRAINING: (
        "Se detectaron brechas sistemáticas en el proceso de verificación ante escenarios de alta presión.",
        "Systematic gaps in the verification process were detected under high-pressure scenarios.",
    ),
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def to_external_insight(result: DiucpResult) -> ExternalInsight:
    """
    Translate a DiucpResult into a market-facing ExternalInsight.

    Pure function. No side effects. No LLM.
    The LLM narrator in Capa 5 can use this as a structured input to
    generate more natural prose — but the structure itself is deterministic.

    Args:
        result: DiucpResult from score_session().

    Returns:
        ExternalInsight with all observable facts and recommendations.
    """
    tier = tier_from_diucp(result.diucp)

    # Collect observations
    obs: list[ProcessObservation] = []

    # Verification depth
    if result.verification_depth >= 4:
        obs.append(_OBSERVATIONS_BY_CONDITION["voice_verification"])
    elif result.verification_depth >= 3:
        obs.append(_OBSERVATIONS_BY_CONDITION["high_verification"])
        obs.append(_OBSERVATIONS_BY_CONDITION["channel_switch"])
    elif result.verification_depth >= 2:
        obs.append(_OBSERVATIONS_BY_CONDITION["high_verification"])
    elif result.verification_depth == 1:
        obs.append(_OBSERVATIONS_BY_CONDITION["superficial_verification"])
    else:
        obs.append(_OBSERVATIONS_BY_CONDITION["no_verification"])

    # Action safety
    if result.action_safety >= 3:
        obs.append(_OBSERVATIONS_BY_CONDITION["dangerous_action_taken"])
    elif result.action_safety <= 1:
        obs.append(_OBSERVATIONS_BY_CONDITION["safe_action_taken"])

    # Context sensitivity
    if result.context_sensitivity >= Decimal("0.75"):
        obs.append(_OBSERVATIONS_BY_CONDITION["consistent_with_context"])
    elif result.context_sensitivity < Decimal("0.50"):
        obs.append(_OBSERVATIONS_BY_CONDITION["inconsistent_with_context"])

    # Decoy
    if result.decoy_interaction:
        obs.append(_OBSERVATIONS_BY_CONDITION["decoy_interaction"])

    # Build summary
    summary_es, summary_en = _SUMMARIES[tier]

    # Trace note (silent failure, reframed organizationally)
    trace_note_es = None
    trace_note_en = None
    if result.silent_system_failure:
        trace_note_es = (
            "Este evento no generó un registro visible para el equipo de seguridad. "
            "Sin registro, el equipo no puede aprender del evento ni correlacionarlo con otros."
        )
        trace_note_en = (
            "This event did not generate a visible record for the security team. "
            "Without a record, the team cannot learn from the event or correlate it with others."
        )

    # Recommendations
    recs = _RECOMMENDATIONS.get(tier, ())
    recs_es = tuple(r[0] for r in recs)
    recs_en = tuple(r[1] for r in recs)

    return ExternalInsight(
        risk_tier=tier,
        summary_es=summary_es,
        summary_en=summary_en,
        observations=tuple(obs),
        leaves_organizational_trace=not result.silent_system_failure,
        trace_note_es=trace_note_es,
        trace_note_en=trace_note_en,
        process_recommendations_es=recs_es,
        process_recommendations_en=recs_en,
        diucp=str(result.diucp),
    )


# ---------------------------------------------------------------------------
# Organizational aggregate
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OrganizationalInsight:
    """
    Aggregate insight for an organization or team.

    This is what the security team sees — not individual data.
    No individual user identifiers. No ranking. No "who failed."

    All counts and rates. Observable patterns only.
    """
    n_sessions: int
    n_users: int   # unique users (no names)

    tier_distribution: dict[str, int]    # RiskTier.value → count
    tier_distribution_pct: dict[str, str]  # RiskTier.value → Decimal as string

    # Key behavioral signals
    silent_failure_rate: str             # Decimal — how many correct but unreported
    verification_gap_rate: str           # Decimal — how many sessions with depth=0
    dangerous_action_rate: str           # Decimal — how many sessions with action_safety>=3

    # Most common behavioral profile
    dominant_profile: str
    dominant_profile_pct: str           # Decimal

    # Organizational framing (process, not people)
    primary_gap_es: str
    primary_gap_en: str


def organizational_insight(
    results: list[DiucpResult],
    *,
    n_users: int,
) -> OrganizationalInsight:
    """
    Compute aggregate organizational insight from a list of DiucpResults.

    Args:
        results: All DiucpResults for this organization's sessions.
        n_users: Number of unique users (for context, not for identification).

    Returns:
        OrganizationalInsight with aggregate patterns. No individual data.
    """
    if not results:
        raise ValueError("organizational_insight requires at least one session.")

    n = len(results)
    n_dec = Decimal(n)

    # Tier distribution
    tier_counts: dict[str, int] = {t.value: 0 for t in RiskTier}
    for r in results:
        tier = tier_from_diucp(r.diucp)
        tier_counts[tier.value] += 1

    tier_pct = {
        k: str((Decimal(v) / n_dec * Decimal("100")).quantize(Decimal("0.1")))
        for k, v in tier_counts.items()
    }

    # Key rates
    silent_failures = sum(1 for r in results if r.silent_system_failure)
    verification_gaps = sum(1 for r in results if r.verification_depth == 0)
    dangerous_actions = sum(1 for r in results if r.action_safety >= 3)

    silent_rate = str((Decimal(silent_failures) / n_dec).quantize(Decimal("0.0001")))
    verification_rate = str((Decimal(verification_gaps) / n_dec).quantize(Decimal("0.0001")))
    dangerous_rate = str((Decimal(dangerous_actions) / n_dec).quantize(Decimal("0.0001")))

    # Dominant profile
    profile_counts = Counter(r.behavioral_profile.value for r in results)
    dominant = profile_counts.most_common(1)[0]
    dominant_pct = str(
        (Decimal(dominant[1]) / n_dec * Decimal("100")).quantize(Decimal("0.1"))
    )

    # Primary gap determination
    if Decimal(silent_rate) > Decimal("0.40"):
        gap_es = (
            "El principal gap detectado es de visibilidad organizacional: "
            "más del 40% de los eventos no generan registro para el equipo de seguridad."
        )
        gap_en = (
            "The primary detected gap is organizational visibility: "
            "more than 40% of events generate no record for the security team."
        )
    elif Decimal(verification_rate) > Decimal("0.30"):
        gap_es = (
            "El principal gap detectado es de proceso de verificación: "
            "más del 30% de las sesiones no incluyeron ningún paso de verificación."
        )
        gap_en = (
            "The primary detected gap is verification process: "
            "more than 30% of sessions included no verification steps."
        )
    elif Decimal(dangerous_rate) > Decimal("0.20"):
        gap_es = (
            "El principal gap detectado es proporcionalidad de acción: "
            "más del 20% de las sesiones incluyeron acciones de alto impacto sin verificación previa."
        )
        gap_en = (
            "The primary detected gap is action proportionality: "
            "more than 20% of sessions included high-impact actions without prior verification."
        )
    else:
        gap_es = "No se detectaron gaps sistémicos mayores. Los resultados están dentro del rango esperado."
        gap_en = "No major systemic gaps detected. Results are within expected range."

    return OrganizationalInsight(
        n_sessions=n,
        n_users=n_users,
        tier_distribution=tier_counts,
        tier_distribution_pct=tier_pct,
        silent_failure_rate=silent_rate,
        verification_gap_rate=verification_rate,
        dangerous_action_rate=dangerous_rate,
        dominant_profile=dominant[0],
        dominant_profile_pct=dominant_pct,
        primary_gap_es=gap_es,
        primary_gap_en=gap_en,
    )
