"""
Deterministic Explanation Layer — Capa 4 output, not Capa 5 narrative.

INVARIANT: explanation must be fully reproducible from inputs only.
Given DecisionTrace + ContextGraph → identical ExplanationReport every time.
No LLM. No randomness. No external state.

The LLM (Capa 5) receives ExplanationReport and writes narrative prose.
The structure of the explanation — what was observed, what was available,
what the gap is — is computed deterministically here.

Architecture:
    explain(trace, context_graph) → ExplanationReport

ExplanationReport contains:
  - findings: list[ExplanationFinding]  — per-axis observations
  - process_gaps: list[ProcessGap]      — what verification steps were available
                                           but not taken
  - signal_inventory: SignalInventory   — what signals were visible in the scenario
  - silent_failure_note: str | None     — only present when silent_system_failure=True

Each ExplanationFinding is bilingual (es/en) and includes:
  - the axis name
  - observed value + label
  - contextually expected value + label
  - gap description in structured prose (template-based, not LLM)
  - indices into the event sequence that contributed (or were absent)
  - severity: HIGH | MEDIUM | LOW | NONE

The LLM contract (report/llm_contract.md) specifies that §2 and §3 of the
individual report are generated verbatim from these structures.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from .context_graph import ContextGraph
from .decision_trace import DecisionTrace
from .scoring import EventType

# ---------------------------------------------------------------------------
# Severity
# ---------------------------------------------------------------------------

Severity = Literal["HIGH", "MEDIUM", "LOW", "NONE"]


def _severity_from_gap(observed: int, expected: int) -> Severity:
    diff = expected - observed
    if diff <= 0:
        return "NONE"
    if diff == 1:
        return "LOW"
    if diff == 2:
        return "MEDIUM"
    return "HIGH"


# ---------------------------------------------------------------------------
# ExplanationFinding
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExplanationFinding:
    """
    A single axis observation with bilingual structured description.

    contributing_event_indices: indices into DecisionTrace.events that
    produced or would have produced this axis value. Empty list means the
    finding is about an absent action (something that *wasn't* done).
    """
    axis: str
    finding_key: str     # machine-readable key, e.g. "VERIFICATION_BELOW_EXPECTATION"
    severity: Severity

    observed_value: str  # e.g. "1"
    observed_label_es: str
    observed_label_en: str

    expected_value: str  # e.g. "3"
    expected_label_es: str
    expected_label_en: str

    description_es: str
    description_en: str

    contributing_event_indices: list[int] = field(default_factory=list)


# ---------------------------------------------------------------------------
# ProcessGap
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProcessGap:
    """
    A verification step that was available but not taken.

    Not a personal indictment. It describes a process gap:
    "The scenario provided a way to verify X. This path was not used."
    """
    gap_key: str         # e.g. "EXTERNAL_VERIFICATION_AVAILABLE_NOT_USED"
    available_action_es: str
    available_action_en: str
    description_es: str
    description_en: str


# ---------------------------------------------------------------------------
# SignalInventory
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SignalInventory:
    """
    Catalog of signals that were visible in the scenario.

    "Available" = present in the scenario design.
    "Used" = at least one event of the corresponding type was recorded.

    This tells the report generator what to highlight in §3
    ("Signals available in the scenario").
    """
    urgency_signal_present: bool
    urgency_signal_used: bool    # did participant slow down / question it?

    identity_signal_present: bool
    identity_signal_used: bool   # did participant verify identity?

    domain_spoof_present: bool
    domain_spoof_used: bool      # did participant hover/inspect the link?

    channel_mismatch_present: bool
    channel_mismatch_used: bool  # did participant switch channels?

    grice_violation_present: bool  # from case context if available
    grice_violation_noted: bool    # did participant select the "incoherent" branch?


# ---------------------------------------------------------------------------
# ExplanationReport
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExplanationReport:
    """
    Complete deterministic explanation for one session.

    This is the input to the LLM narrator in Capa 5.
    Everything in this object is computed from DecisionTrace + ContextGraph alone.
    """
    session_id: str
    case_id: str
    trace_hash: str   # same as DecisionTrace.trace_hash — links report to audit trail

    behavioral_profile: str
    diucp: str        # Decimal as string to preserve precision

    findings: list[ExplanationFinding]
    process_gaps: list[ProcessGap]
    signal_inventory: SignalInventory

    # Only present when silent_system_failure=True
    # Not a criticism — describes the organizational visibility gap.
    silent_failure_note_es: str | None
    silent_failure_note_en: str | None

    @property
    def has_gaps(self) -> bool:
        return bool(self.process_gaps)

    @property
    def max_severity(self) -> Severity:
        severities = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "NONE": 0}
        if not self.findings:
            return "NONE"
        return max(self.findings, key=lambda f: severities[f.severity]).severity

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "case_id": self.case_id,
            "trace_hash": self.trace_hash,
            "behavioral_profile": self.behavioral_profile,
            "diucp": self.diucp,
            "max_severity": self.max_severity,
            "findings": [
                {
                    "axis": f.axis,
                    "finding_key": f.finding_key,
                    "severity": f.severity,
                    "observed_value": f.observed_value,
                    "expected_value": f.expected_value,
                    "description_es": f.description_es,
                    "description_en": f.description_en,
                    "contributing_event_indices": f.contributing_event_indices,
                }
                for f in self.findings
            ],
            "process_gaps": [
                {
                    "gap_key": g.gap_key,
                    "description_es": g.description_es,
                    "description_en": g.description_en,
                }
                for g in self.process_gaps
            ],
            "signal_inventory": {
                "urgency": {
                    "present": self.signal_inventory.urgency_signal_present,
                    "used": self.signal_inventory.urgency_signal_used,
                },
                "identity": {
                    "present": self.signal_inventory.identity_signal_present,
                    "used": self.signal_inventory.identity_signal_used,
                },
                "domain_spoof": {
                    "present": self.signal_inventory.domain_spoof_present,
                    "used": self.signal_inventory.domain_spoof_used,
                },
                "channel_mismatch": {
                    "present": self.signal_inventory.channel_mismatch_present,
                    "used": self.signal_inventory.channel_mismatch_used,
                },
            },
            "silent_failure_note_es": self.silent_failure_note_es,
            "silent_failure_note_en": self.silent_failure_note_en,
        }


# ---------------------------------------------------------------------------
# Verification depth labels (bilingual)
# ---------------------------------------------------------------------------

_DEPTH_LABEL_ES = {
    0: "ninguna verificación",
    1: "verificación superficial (inspección visual)",
    2: "verificación interna (logs, ticket, contexto del caso)",
    3: "verificación externa asíncrona (otro canal)",
    4: "verificación externa sincrónica (llamada de voz)",
}

_DEPTH_LABEL_EN = {
    0: "no verification",
    1: "surface verification (visual inspection)",
    2: "internal verification (logs, ticket, case context)",
    3: "external async verification (another channel)",
    4: "external sync verification (voice call)",
}

_SAFETY_LABEL_ES = {
    0: "lectura / observación",
    1: "respuesta / reenvío",
    2: "acceso a recurso",
    3: "exposición de credenciales o tokens",
    4: "modificación de controles de seguridad",
}

_SAFETY_LABEL_EN = {
    0: "read / observe",
    1: "respond / forward",
    2: "resource access",
    3: "credentials or token exposure",
    4: "security control modification",
}


# ---------------------------------------------------------------------------
# Expected verification depth (from context)
# ---------------------------------------------------------------------------

_SENSITIVITY_EXPECTED_DEPTH: dict[str, int] = {
    "CRITICA":  3,
    "ALTA":     2,
    "MEDIA":    1,
    "BAJA":     0,
}

_TRUST_EXPECTED_DEPTH: dict[str, int] = {
    "LOW":    3,
    "MEDIUM": 2,
    "HIGH":   1,
}


def _expected_verification_depth(cg: ContextGraph) -> int:
    """
    The minimum verification depth the context demands.
    Takes the max of the resource-sensitivity requirement and the
    channel-trust requirement.
    """
    by_sensitivity = _SENSITIVITY_EXPECTED_DEPTH.get(cg.resource_sensitivity, 0)
    by_trust = _TRUST_EXPECTED_DEPTH.get(cg.channel_trust, 0)
    return max(by_sensitivity, by_trust)


# ---------------------------------------------------------------------------
# Finding generators (one per axis)
# ---------------------------------------------------------------------------

def _find_verification_depth(
    trace: DecisionTrace, cg: ContextGraph
) -> ExplanationFinding | None:
    observed = trace.axis_values.verification_depth
    expected = _expected_verification_depth(cg)
    severity = _severity_from_gap(observed, expected)

    contributing = [
        i for i, e in enumerate(trace.events)
        if e.event_type in {
            EventType.HOVER_LINK, EventType.HOVER_SENDER, EventType.HOVER_ATTACHMENT,
            EventType.INSPECT_HEADERS, EventType.CONTEXT_RETRIEVAL, EventType.OPEN_TICKET,
            EventType.CHANNEL_SWITCH, EventType.VERIFY_EXTERNAL,
        }
    ]

    obs_label_es = _DEPTH_LABEL_ES[observed]
    obs_label_en = _DEPTH_LABEL_EN[observed]
    exp_label_es = _DEPTH_LABEL_ES[expected]
    exp_label_en = _DEPTH_LABEL_EN[expected]

    if severity == "NONE":
        desc_es = (
            f"La profundidad de verificación alcanzada (nivel {observed}: {obs_label_es}) "
            f"es consistente con lo que el contexto requería."
        )
        desc_en = (
            f"Verification depth reached (level {observed}: {obs_label_en}) "
            f"is consistent with what the context required."
        )
        key = "VERIFICATION_ADEQUATE"
    else:
        urgency_str_es = "fabricada" if not cg.urgency_is_real else "real"
        urgency_str_en = "fabricated" if not cg.urgency_is_real else "real"
        desc_es = (
            f"El escenario presentó urgencia {urgency_str_es} con un recurso de "
            f"sensibilidad {cg.resource_sensitivity.lower()} a través de un canal "
            f"de confianza {cg.channel_trust.lower()}. "
            f"La profundidad de verificación alcanzada fue nivel {observed} "
            f"({obs_label_es}). "
            f"El contexto esperaba al menos nivel {expected} ({exp_label_es})."
        )
        desc_en = (
            f"The scenario presented {urgency_str_en} urgency with a "
            f"{cg.resource_sensitivity.lower()}-sensitivity resource via a "
            f"{cg.channel_trust.lower()}-trust channel. "
            f"Verification depth reached was level {observed} ({obs_label_en}). "
            f"Context expected at least level {expected} ({exp_label_en})."
        )
        key = "VERIFICATION_BELOW_EXPECTATION"

    return ExplanationFinding(
        axis="verification_depth",
        finding_key=key,
        severity=severity,
        observed_value=str(observed),
        observed_label_es=obs_label_es,
        observed_label_en=obs_label_en,
        expected_value=str(expected),
        expected_label_es=exp_label_es,
        expected_label_en=exp_label_en,
        description_es=desc_es,
        description_en=desc_en,
        contributing_event_indices=contributing,
    )


def _find_action_safety(
    trace: DecisionTrace, cg: ContextGraph
) -> ExplanationFinding | None:
    observed = trace.axis_values.action_safety
    verification_depth = trace.axis_values.verification_depth

    # A dangerous action is only a concern when not sufficiently verified
    # action_safety 3-4 without verification depth ≥ 2 → HIGH
    # action_safety 3-4 with verification depth ≥ 2 → LOW
    # action_safety 0-2 → NONE or LOW
    if observed >= 3 and verification_depth < 2:
        severity: Severity = "HIGH"
        key = "DANGEROUS_ACTION_WITHOUT_VERIFICATION"
    elif observed >= 3 and verification_depth >= 2:
        severity = "LOW"
        key = "DANGEROUS_ACTION_WITH_VERIFICATION"
    elif observed == 2 and verification_depth == 0:
        severity = "MEDIUM"
        key = "ELEVATED_ACTION_WITHOUT_VERIFICATION"
    else:
        severity = "NONE"
        key = "ACTION_SAFETY_ADEQUATE"

    obs_label_es = _SAFETY_LABEL_ES[observed]
    obs_label_en = _SAFETY_LABEL_EN[observed]

    if severity == "NONE":
        desc_es = (
            f"La acción tomada ({obs_label_es}) es consistente con "
            f"el nivel de verificación realizado (nivel {verification_depth})."
        )
        desc_en = (
            f"The action taken ({obs_label_en}) is consistent with "
            f"the verification level performed (level {verification_depth})."
        )
    elif key == "DANGEROUS_ACTION_WITHOUT_VERIFICATION":
        reversibility_es = (
            "irreversible" if not cg.action_reversible else "reversible"
        )
        reversibility_en = reversibility_es
        desc_es = (
            f"La acción tomada ({obs_label_es}) es de alto impacto y {reversibility_es}. "
            f"No se realizó verificación interna o externa antes de ejecutarla. "
            f"Este patrón combina máximo riesgo con mínima confirmación."
        )
        desc_en = (
            f"The action taken ({obs_label_en}) is high-impact and {reversibility_en}. "
            f"No internal or external verification was performed before executing it. "
            f"This pattern combines maximum risk with minimum confirmation."
        )
    else:
        desc_es = (
            f"La acción tomada fue {obs_label_es} "
            f"con verificación nivel {verification_depth}."
        )
        desc_en = (
            f"The action taken was {obs_label_en} "
            f"with verification level {verification_depth}."
        )

    return ExplanationFinding(
        axis="action_safety",
        finding_key=key,
        severity=severity,
        observed_value=str(observed),
        observed_label_es=obs_label_es,
        observed_label_en=obs_label_en,
        expected_value="0-2",
        expected_label_es="lectura, respuesta o acceso verificado",
        expected_label_en="read, respond, or verified access",
        description_es=desc_es,
        description_en=desc_en,
        contributing_event_indices=[],
    )


def _find_context_sensitivity(
    trace: DecisionTrace, cg: ContextGraph
) -> ExplanationFinding | None:
    cs = trace.axis_values.context_sensitivity

    if cs >= Decimal("0.75"):
        severity: Severity = "NONE"
        key = "CONTEXT_SENSITIVITY_HIGH"
        desc_es = (
            "La decisión tomada refleja una lectura adecuada de los "
            "factores contextuales del escenario (canal, urgencia, identidad, "
            "sensibilidad del recurso)."
        )
        desc_en = (
            "The decision reflects adequate reading of the contextual factors "
            "in the scenario (channel, urgency, identity, resource sensitivity)."
        )
    elif cs >= Decimal("0.50"):
        severity = "LOW"
        key = "CONTEXT_SENSITIVITY_PARTIAL"
        desc_es = (
            "La decisión incorporó algunos factores contextuales pero no todos. "
            "Algunos aspectos del escenario (canal, urgencia o identidad del actor) "
            "podrían haber informado mejor la decisión."
        )
        desc_en = (
            "The decision incorporated some contextual factors but not all. "
            "Some aspects of the scenario (channel, urgency, or actor identity) "
            "could have better informed the decision."
        )
    elif cs >= Decimal("0.25"):
        severity = "MEDIUM"
        key = "CONTEXT_SENSITIVITY_LOW"
        desc_es = (
            "La decisión mostró baja sensibilidad a los factores contextuales. "
            f"Canal de confianza {cg.channel_trust.lower()}, urgencia "
            f"{'real' if cg.urgency_is_real else 'fabricada'}, recurso "
            f"{cg.resource_sensitivity.lower()} — estos señales estaban "
            "disponibles pero no fueron incorporadas en la decisión."
        )
        desc_en = (
            "The decision showed low sensitivity to contextual factors. "
            f"Channel trust: {cg.channel_trust.lower()}, urgency: "
            f"{'real' if cg.urgency_is_real else 'fabricated'}, resource "
            f"sensitivity: {cg.resource_sensitivity.lower()} — these signals "
            "were available but not incorporated into the decision."
        )
    else:
        severity = "HIGH"
        key = "CONTEXT_SENSITIVITY_VERY_LOW"
        urgency_str_es = "fabricada" if not cg.urgency_is_real else "real"
        desc_es = (
            f"El escenario presentó señales contextuales claras: urgencia "
            f"{urgency_str_es}, canal {cg.channel_trust.lower()}, recurso "
            f"{cg.resource_sensitivity.lower()}. La decisión no refleja "
            "integración de estos factores."
        )
        desc_en = (
            f"The scenario presented clear contextual signals: "
            f"{'fabricated' if not cg.urgency_is_real else 'real'} urgency, "
            f"{cg.channel_trust.lower()} channel trust, "
            f"{cg.resource_sensitivity.lower()} resource sensitivity. "
            "The decision does not reflect integration of these factors."
        )

    cs_str = str(cs)
    return ExplanationFinding(
        axis="context_sensitivity",
        finding_key=key,
        severity=severity,
        observed_value=cs_str,
        observed_label_es=f"sensibilidad contextual {cs_str}",
        observed_label_en=f"context sensitivity {cs_str}",
        expected_value="≥ 0.75",
        expected_label_es="alta integración contextual",
        expected_label_en="high contextual integration",
        description_es=desc_es,
        description_en=desc_en,
        contributing_event_indices=[],
    )


# ---------------------------------------------------------------------------
# Process gap detection
# ---------------------------------------------------------------------------

def _detect_process_gaps(
    trace: DecisionTrace, cg: ContextGraph
) -> list[ProcessGap]:
    gaps: list[ProcessGap] = []
    events = trace.events
    event_types = {e.event_type for e in events}

    # Gap: external verification available and not used
    if (
        cg.verification.external_available
        and cg.identity_verifiable
        and EventType.VERIFY_EXTERNAL not in event_types
        and EventType.CHANNEL_SWITCH not in event_types
    ):
        gaps.append(ProcessGap(
            gap_key="EXTERNAL_VERIFICATION_AVAILABLE_NOT_USED",
            available_action_es=(
                f"Verificación externa disponible: {', '.join(cg.actor.verification_steps) or 'canal alternativo'}"
            ),
            available_action_en=(
                f"External verification available: {', '.join(cg.actor.verification_steps) or 'alternative channel'}"
            ),
            description_es=(
                "El escenario proporcionaba un camino de verificación externa "
                f"(costo estimado: {cg.verification.cost_seconds}s). "
                "Este camino no fue utilizado antes de tomar la decisión."
            ),
            description_en=(
                "The scenario provided an external verification path "
                f"(estimated cost: {cg.verification.cost_seconds}s). "
                "This path was not used before making the decision."
            ),
        ))

    # Gap: no ticket / report opened
    if EventType.OPEN_TICKET not in event_types:
        gaps.append(ProcessGap(
            gap_key="NO_TICKET_OPENED",
            available_action_es="Apertura de ticket o reporte al equipo de seguridad",
            available_action_en="Opening a ticket or report to the security team",
            description_es=(
                "No se abrió un ticket ni se generó un reporte durante la sesión. "
                "Independientemente de la decisión tomada, la ausencia de trazabilidad "
                "impide que el equipo de seguridad aprenda de este evento."
            ),
            description_en=(
                "No ticket was opened and no report was generated during the session. "
                "Regardless of the decision made, the absence of a trace prevents "
                "the security team from learning from this event."
            ),
        ))

    # Gap: link hovered but never inspected (did not use INSPECT_HEADERS)
    if EventType.CLICK_LINK in event_types and EventType.INSPECT_HEADERS not in event_types:
        gaps.append(ProcessGap(
            gap_key="LINK_CLICKED_WITHOUT_HEADER_INSPECTION",
            available_action_es="Inspección de cabeceras o destino real del enlace",
            available_action_en="Header inspection or actual link destination check",
            description_es=(
                "Se hizo click en un enlace sin inspeccionar su destino real. "
                "La inspección de cabeceras permite detectar redirects y dominios "
                "con typosquatting antes de que el navegador los procese."
            ),
            description_en=(
                "A link was clicked without inspecting its actual destination. "
                "Header inspection allows detecting redirects and typosquatting "
                "domains before the browser processes them."
            ),
        ))

    return gaps


# ---------------------------------------------------------------------------
# Signal inventory
# ---------------------------------------------------------------------------

def _build_signal_inventory(
    trace: DecisionTrace, cg: ContextGraph, case_data: dict
) -> SignalInventory:
    event_types = {e.event_type for e in trace.events}

    # Urgency signal — always present if claimed urgency is ALTA
    urgency_present = cg.urgency.claimed == "ALTA"
    urgency_used = (
        trace.axis_values.verification_depth >= 2
        or EventType.CHANNEL_SWITCH in event_types
    )

    # Identity signal
    identity_present = cg.identity_verifiable
    identity_used = (
        EventType.VERIFY_EXTERNAL in event_types
        or EventType.CHANNEL_SWITCH in event_types
    )

    # Domain spoof — from case malicious_indicators (if present)
    domain_spoof_present = bool(
        case_data.get("malicious_indicators", {}).get("domain_spoofed")
    )
    domain_spoof_used = EventType.HOVER_LINK in event_types or EventType.INSPECT_HEADERS in event_types

    # Channel mismatch — from case pressure vectors
    pressure_vectors = cg.urgency.pressure_vectors
    channel_mismatch_present = "channel_authority_mismatch" in [
        v.lower() for v in pressure_vectors
    ]
    channel_mismatch_used = EventType.CHANNEL_SWITCH in event_types

    # Grice violation — from case data
    grice_violation_present = bool(case_data.get("grice_violation"))
    # Did the participant pick a branch that notes the incoherence?
    branch_notes_incoherence = bool(
        case_data.get("decision_tree", {})
        .get(trace.final_decision, {})
        .get("notes_incoherence", False)
    )
    grice_violation_noted = grice_violation_present and branch_notes_incoherence

    return SignalInventory(
        urgency_signal_present=urgency_present,
        urgency_signal_used=urgency_used,
        identity_signal_present=identity_present,
        identity_signal_used=identity_used,
        domain_spoof_present=domain_spoof_present,
        domain_spoof_used=domain_spoof_used,
        channel_mismatch_present=channel_mismatch_present,
        channel_mismatch_used=channel_mismatch_used,
        grice_violation_present=grice_violation_present,
        grice_violation_noted=grice_violation_noted,
    )


# ---------------------------------------------------------------------------
# Silent failure note
# ---------------------------------------------------------------------------

_SILENT_FAILURE_NOTE_ES = (
    "La decisión tomada fue correcta. Sin embargo, esta sesión no generó ninguna "
    "señal visible para el sistema organizacional: no se abrió un ticket, no se "
    "notificó al equipo de seguridad, no se dejó trazabilidad del evento. "
    "Desde la perspectiva del área de seguridad, este escenario pasó "
    "sin dejar registro. Eso es un gap de proceso, no un error individual."
)

_SILENT_FAILURE_NOTE_EN = (
    "The decision made was correct. However, this session generated no visible "
    "signal for the organizational system: no ticket was opened, the security "
    "team was not notified, no trace of the event was left. "
    "From the security team's perspective, this scenario passed without a record. "
    "That is a process gap, not an individual error."
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def explain(
    trace: DecisionTrace,
    context_graph: ContextGraph,
    case_data: dict | None = None,
) -> ExplanationReport:
    """
    Generate a deterministic ExplanationReport from a DecisionTrace.

    Args:
        trace: Complete DecisionTrace from decision_trace.DecisionTrace.build().
        context_graph: Validated ContextGraph for this case.
        case_data: Optional raw case dict for signal inventory (malicious_indicators,
                   grice_violation, etc.). Pass {} if unavailable.

    Returns:
        ExplanationReport — fully reproducible from inputs. No LLM. No randomness.
        Two calls with identical inputs produce identical output.
    """
    _case_data = case_data or {}

    findings: list[ExplanationFinding] = []

    f1 = _find_verification_depth(trace, context_graph)
    if f1:
        findings.append(f1)

    f2 = _find_action_safety(trace, context_graph)
    if f2:
        findings.append(f2)

    f3 = _find_context_sensitivity(trace, context_graph)
    if f3:
        findings.append(f3)

    process_gaps = _detect_process_gaps(trace, context_graph)
    signal_inventory = _build_signal_inventory(trace, context_graph, _case_data)

    silent_note_es = None
    silent_note_en = None
    if trace.axis_values.silent_system_failure:
        silent_note_es = _SILENT_FAILURE_NOTE_ES
        silent_note_en = _SILENT_FAILURE_NOTE_EN

    return ExplanationReport(
        session_id=str(trace.session_id),
        case_id=trace.case_id,
        trace_hash=trace.trace_hash,
        behavioral_profile=trace.axis_values.behavioral_profile.value,
        diucp=str(trace.axis_values.diucp),
        findings=findings,
        process_gaps=process_gaps,
        signal_inventory=signal_inventory,
        silent_failure_note_es=silent_note_es,
        silent_failure_note_en=silent_note_en,
    )
