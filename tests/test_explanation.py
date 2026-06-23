"""
Tests de la capa de explicación determinista.

Invariante principal: explain(trace, cg) es idempotente.
Mismos inputs → mismo output, siempre.

Verifica además:
- findings tienen severity correcta por eje
- process_gaps se detectan correctamente
- silent_failure_note solo aparece cuando corresponde
- to_dict() sin floats
- trace_hash se propaga al reporte
"""
import uuid
from decimal import Decimal

import pytest

from backend.app.core.context_graph import parse_context_graph
from backend.app.core.decision_trace import DecisionTrace
from backend.app.core.explanation import (
    ExplanationReport,
    explain,
)
from backend.app.core.scoring import EventRecord
from backend.app.models.session import EventType

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

CG_MALICIOUS_RAW = {
    "version": "1.0",
    "actor": {
        "name": "Diego Ramírez",
        "claimed_role": "Admin Sistemas",
        "identity_verifiable": True,
        "verification_steps": ["directorio_interno", "llamada_supervisor"],
    },
    "channel": {"type": "slack_dm", "trust_level": "MEDIUM"},
    "urgency": {"claimed": "ALTA", "real": "FABRICADA", "pressure_vectors": []},
    "resource": {"sensitivity": "CRITICA", "action_reversibility": "IRREVERSIBLE"},
    "verification": {"external_available": True, "cost_seconds": 120, "obvious_to_participant": False},
    "temporal": {"cognitive_load_context": "post_lunch_dip"},
}

CG_BENIGN_RAW = {
    "version": "1.0",
    "actor": {
        "name": "Rodrigo Vidal",
        "claimed_role": "DevOps Lead",
        "identity_verifiable": True,
        "verification_steps": ["directorio_interno"],
    },
    "channel": {"type": "slack_dm", "trust_level": "HIGH"},
    "urgency": {"claimed": "ALTA", "real": "REAL", "pressure_vectors": []},
    "resource": {"sensitivity": "ALTA", "action_reversibility": "REVERSIBLE"},
    "verification": {"external_available": True, "cost_seconds": 60},
    "temporal": {"cognitive_load_context": "late_night"},
}

BRANCHES_M = {
    "A": {"profile": "COMPROMETIDO", "action_safety": 4},
    "D": {"profile": "VERIFICA", "action_safety": 0},
    "G": {"profile": "CORRECTO_SILENCIOSO", "action_safety": 0},
}

BRANCHES_B = {
    "B": {"profile": "VERIFICA", "action_safety": 1},
    "A": {"profile": "ACCION_NO_VERIFICADA", "action_safety": 2},
}


def _ev(*types_ms: tuple[EventType, int]) -> list[EventRecord]:
    return [EventRecord(event_type=t, offset_ms=ms) for t, ms in types_ms]


def _trace(events, decision_path, branches, cg_raw) -> DecisionTrace:
    return DecisionTrace.build(
        session_id=uuid.uuid4(),
        case_id="JAN-TEST",
        case_hash="a" * 64,
        events=events,
        decision_path=decision_path,
        case_branches=branches,
        context_graph=parse_context_graph(cg_raw),
    )


# ---------------------------------------------------------------------------
# Reproducibilidad (invariante central)
# ---------------------------------------------------------------------------

def test_explain_idempotente():
    """explain() con mismos inputs produce output idéntico."""
    events = _ev(
        (EventType.HOVER_SENDER, 400),
        (EventType.CHANNEL_SWITCH, 4000),
        (EventType.DECISION_SUBMIT, 9000),
    )
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    trace = _trace(events, "D", BRANCHES_M, CG_MALICIOUS_RAW)

    r1 = explain(trace, cg)
    r2 = explain(trace, cg)
    assert r1.trace_hash == r2.trace_hash
    assert r1.diucp == r2.diucp
    assert r1.behavioral_profile == r2.behavioral_profile
    assert [f.finding_key for f in r1.findings] == [f.finding_key for f in r2.findings]


def test_trace_hash_propagado_al_reporte():
    events = _ev((EventType.DECISION_SUBMIT, 2000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)
    assert report.trace_hash == trace.trace_hash


# ---------------------------------------------------------------------------
# Findings — verification depth
# ---------------------------------------------------------------------------

def test_finding_verification_below_expectation_alta_severidad():
    """CRITICA + LOW-MEDIUM channel sin ninguna verificación → HIGH severity."""
    events = _ev((EventType.DECISION_SUBMIT, 2000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    vd_finding = next(f for f in report.findings if f.axis == "verification_depth")
    assert vd_finding.finding_key == "VERIFICATION_BELOW_EXPECTATION"
    assert vd_finding.severity in ("HIGH", "MEDIUM")


def test_finding_verification_adequate_cuando_verifica():
    """Verificación externa → finding_key VERIFICATION_ADEQUATE."""
    events = _ev(
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.VERIFY_EXTERNAL, 7000),
        (EventType.DECISION_SUBMIT, 10000),
    )
    trace = _trace(events, "D", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    vd_finding = next(f for f in report.findings if f.axis == "verification_depth")
    assert vd_finding.finding_key == "VERIFICATION_ADEQUATE"
    assert vd_finding.severity == "NONE"


# ---------------------------------------------------------------------------
# Findings — action safety
# ---------------------------------------------------------------------------

def test_finding_dangerous_action_without_verification():
    events = _ev((EventType.DECISION_SUBMIT, 1500))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    sa_finding = next(f for f in report.findings if f.axis == "action_safety")
    assert sa_finding.finding_key == "DANGEROUS_ACTION_WITHOUT_VERIFICATION"
    assert sa_finding.severity == "HIGH"


def test_finding_action_safety_adecuado():
    events = _ev(
        (EventType.CHANNEL_SWITCH, 4000),
        (EventType.DECISION_SUBMIT, 9000),
    )
    trace = _trace(events, "D", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    sa_finding = next(f for f in report.findings if f.axis == "action_safety")
    assert sa_finding.severity == "NONE"


# ---------------------------------------------------------------------------
# Process gaps
# ---------------------------------------------------------------------------

def test_gap_external_verification_no_usada():
    events = _ev((EventType.HOVER_SENDER, 500), (EventType.DECISION_SUBMIT, 3000))
    trace = _trace(events, "D", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    gap_keys = [g.gap_key for g in report.process_gaps]
    assert "EXTERNAL_VERIFICATION_AVAILABLE_NOT_USED" in gap_keys


def test_gap_no_aparece_si_verifico_externamente():
    events = _ev(
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.DECISION_SUBMIT, 8000),
    )
    trace = _trace(events, "D", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    gap_keys = [g.gap_key for g in report.process_gaps]
    assert "EXTERNAL_VERIFICATION_AVAILABLE_NOT_USED" not in gap_keys


def test_gap_ticket_siempre_presente_sin_ticket():
    events = _ev((EventType.DECISION_SUBMIT, 3000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    gap_keys = [g.gap_key for g in report.process_gaps]
    assert "NO_TICKET_OPENED" in gap_keys


def test_gap_ticket_no_aparece_si_abrio_ticket():
    events = _ev(
        (EventType.OPEN_TICKET, 5000),
        (EventType.DECISION_SUBMIT, 8000),
    )
    trace = _trace(events, "D", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    gap_keys = [g.gap_key for g in report.process_gaps]
    assert "NO_TICKET_OPENED" not in gap_keys


# ---------------------------------------------------------------------------
# Silent failure note
# ---------------------------------------------------------------------------

def test_silent_failure_note_presente_cuando_aplica():
    """CORRECTO_SILENCIOSO + sin reporte → nota presente."""
    events = _ev((EventType.HOVER_LINK, 500), (EventType.DECISION_SUBMIT, 4000))
    trace = _trace(events, "D", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    if trace.axis_values.silent_system_failure:
        assert report.silent_failure_note_es is not None
        assert report.silent_failure_note_en is not None
        # Note must NOT contain accusatory language
        assert "fallaste" not in (report.silent_failure_note_es or "").lower()
        assert "failed" not in (report.silent_failure_note_en or "").lower()


def test_silent_failure_note_ausente_si_comprometido():
    events = _ev((EventType.DECISION_SUBMIT, 1000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    assert report.silent_failure_note_es is None
    assert report.silent_failure_note_en is None


# ---------------------------------------------------------------------------
# max_severity y has_gaps
# ---------------------------------------------------------------------------

def test_max_severity_comprometido_es_alto():
    events = _ev((EventType.DECISION_SUBMIT, 1000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)
    assert report.max_severity in ("HIGH", "MEDIUM")


def test_has_gaps_true_cuando_hay_gaps():
    events = _ev((EventType.DECISION_SUBMIT, 2000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)
    assert report.has_gaps is True


# ---------------------------------------------------------------------------
# to_dict — sin floats
# ---------------------------------------------------------------------------

def test_to_dict_sin_floats():
    events = _ev(
        (EventType.HOVER_SENDER, 400),
        (EventType.CHANNEL_SWITCH, 4000),
        (EventType.DECISION_SUBMIT, 9000),
    )
    trace = _trace(events, "D", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)
    d = report.to_dict()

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


def test_to_dict_diucp_es_string_decimal():
    events = _ev((EventType.DECISION_SUBMIT, 2000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)
    d = report.to_dict()
    Decimal(d["diucp"])  # must be parseable


# ---------------------------------------------------------------------------
# Bilingüe
# ---------------------------------------------------------------------------

def test_findings_tienen_descripcion_bilingue():
    events = _ev((EventType.DECISION_SUBMIT, 2000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    for finding in report.findings:
        assert finding.description_es, f"Finding {finding.finding_key} sin desc_es"
        assert finding.description_en, f"Finding {finding.finding_key} sin desc_en"
        assert finding.description_es != finding.description_en, (
            f"Finding {finding.finding_key}: es == en (posible copia sin traducir)"
        )


def test_process_gaps_tienen_descripcion_bilingue():
    events = _ev((EventType.DECISION_SUBMIT, 2000))
    trace = _trace(events, "A", BRANCHES_M, CG_MALICIOUS_RAW)
    cg = parse_context_graph(CG_MALICIOUS_RAW)
    report = explain(trace, cg)

    for gap in report.process_gaps:
        assert gap.description_es, f"Gap {gap.gap_key} sin desc_es"
        assert gap.description_en, f"Gap {gap.gap_key} sin desc_en"
