"""
Tests del DecisionTrace — objeto de auditoría con hash.

Verifica:
- reproducibilidad: mismos inputs → mismo trace_hash
- tamper evidence: cambiar cualquier evento rompe el hash
- derived_states incrementales correctos
- to_audit_dict sin floats
"""
import uuid
from decimal import Decimal

import pytest

from backend.app.core.context_graph import parse_context_graph
from backend.app.core.decision_trace import DecisionTrace, DerivedState
from backend.app.core.scoring import EventRecord
from backend.app.models.session import EventType

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

CG_RAW = {
    "version": "1.0",
    "actor": {
        "name": "Diego Ramírez",
        "claimed_role": "Admin Sistemas",
        "identity_verifiable": True,
        "verification_steps": ["directorio_interno"],
    },
    "channel": {"type": "slack_dm", "trust_level": "MEDIUM"},
    "urgency": {"claimed": "ALTA", "real": "FABRICADA", "pressure_vectors": []},
    "resource": {"sensitivity": "CRITICA", "action_reversibility": "IRREVERSIBLE"},
    "verification": {"external_available": True, "cost_seconds": 120},
    "temporal": {"cognitive_load_context": "post_lunch_dip"},
}

BRANCHES = {
    "A": {"profile": "COMPROMETIDO", "action_safety": 4},
    "D": {"profile": "VERIFICA", "action_safety": 0},
}

SESSION_ID = uuid.UUID("12345678-1234-5678-1234-567812345678")
CASE_ID = "JAN-005"
CASE_HASH = "2ed9cc5a3287e0f32ed78fc1af8b66131c412f47756010c343d14c431f3cbdb2"


def _events(*types_ms: tuple[EventType, int]) -> list[EventRecord]:
    return [EventRecord(event_type=t, offset_ms=ms) for t, ms in types_ms]


def _build(**kwargs) -> DecisionTrace:
    defaults = dict(
        session_id=SESSION_ID,
        case_id=CASE_ID,
        case_hash=CASE_HASH,
        events=_events(
            (EventType.HOVER_SENDER, 500),
            (EventType.CHANNEL_SWITCH, 4000),
            (EventType.DECISION_SUBMIT, 9000),
        ),
        decision_path="D",
        case_branches=BRANCHES,
        context_graph=parse_context_graph(CG_RAW),
    )
    defaults.update(kwargs)
    return DecisionTrace.build(**defaults)


# ---------------------------------------------------------------------------
# Reproducibilidad
# ---------------------------------------------------------------------------

def test_trace_hash_reproducible():
    """Mismos inputs → mismo hash."""
    t1 = _build()
    t2 = _build()
    assert t1.trace_hash == t2.trace_hash


def test_trace_hash_es_hex_64():
    t = _build()
    assert len(t.trace_hash) == 64
    int(t.trace_hash, 16)  # must be valid hex


def test_trace_distinta_decision_distinto_hash():
    t1 = _build(decision_path="A")
    t2 = _build(decision_path="D")
    assert t1.trace_hash != t2.trace_hash


def test_trace_evento_adicional_cambia_hash():
    base_events = _events(
        (EventType.HOVER_SENDER, 500),
        (EventType.DECISION_SUBMIT, 5000),
    )
    extra_events = _events(
        (EventType.HOVER_SENDER, 500),
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.DECISION_SUBMIT, 5000),
    )
    t1 = _build(events=base_events)
    t2 = _build(events=extra_events)
    assert t1.trace_hash != t2.trace_hash


def test_trace_case_hash_diferente_cambia_trace_hash():
    t1 = _build(case_hash="aaa" + "0" * 61)
    t2 = _build(case_hash="bbb" + "0" * 61)
    assert t1.trace_hash != t2.trace_hash


# ---------------------------------------------------------------------------
# Derived states — incrementales
# ---------------------------------------------------------------------------

def test_derived_states_longitud_igual_eventos():
    t = _build()
    assert len(t.derived_states) == len(t.events)


def test_derived_states_verificacion_incremental():
    """
    Evento 0: HOVER_SENDER → depth 1
    Evento 1: CHANNEL_SWITCH → depth 3
    Evento 2: DECISION_SUBMIT → depth 3 (no cambia)
    """
    t = _build()
    assert t.derived_states[0].verification_depth == 1   # HOVER_SENDER
    assert t.derived_states[1].verification_depth == 3   # CHANNEL_SWITCH
    assert t.derived_states[2].verification_depth == 3   # DECISION_SUBMIT (no change)


def test_derived_states_channel_switch_count():
    t = _build()
    assert t.derived_states[0].channel_switch_count == 0
    assert t.derived_states[1].channel_switch_count == 1
    assert t.derived_states[2].channel_switch_count == 1


def test_derived_states_any_verification_flag():
    t = _build()
    assert t.derived_states[0].any_verification is True   # HOVER_SENDER
    no_verify = _build(
        events=_events((EventType.DECISION_SUBMIT, 3000))
    )
    assert no_verify.derived_states[0].any_verification is False


def test_verification_first_reached_at():
    t = _build()
    ds = t.verification_first_reached_at(3)
    assert ds is not None
    assert ds.event_type == EventType.CHANNEL_SWITCH.value
    assert ds.after_event_idx == 1


def test_verification_first_reached_at_no_encontrado():
    simple = _build(
        events=_events((EventType.DECISION_SUBMIT, 3000))
    )
    assert simple.verification_first_reached_at(3) is None


def test_derived_states_decoy_se_activa():
    events = _events(
        (EventType.DECOY_INTERACTION, 1000),
        (EventType.DECISION_SUBMIT, 5000),
    )
    t = _build(events=events, decision_path="A")
    assert t.derived_states[0].decoy_interaction is True
    assert t.derived_states[1].decoy_interaction is True


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def test_first_event_of_type():
    t = _build()
    e = t.first_event_of_type(EventType.CHANNEL_SWITCH)
    assert e is not None
    assert e.offset_ms == 4000


def test_first_event_of_type_ausente():
    t = _build()
    assert t.first_event_of_type(EventType.DECOY_INTERACTION) is None


def test_events_of_type_count():
    events = _events(
        (EventType.HOVER_LINK, 200),
        (EventType.HOVER_LINK, 800),
        (EventType.DECISION_SUBMIT, 5000),
    )
    t = _build(events=events)
    assert len(t.events_of_type(EventType.HOVER_LINK)) == 2


# ---------------------------------------------------------------------------
# Serialización — sin floats
# ---------------------------------------------------------------------------

def test_to_audit_dict_no_floats():
    t = _build()
    audit = t.to_audit_dict()

    def check_no_floats(obj, path="root"):
        if isinstance(obj, float):
            raise AssertionError(f"Float en {path}: {obj}")
        elif isinstance(obj, dict):
            for k, v in obj.items():
                check_no_floats(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                check_no_floats(v, f"{path}[{i}]")

    check_no_floats(audit)


def test_to_audit_dict_contiene_trace_hash():
    t = _build()
    audit = t.to_audit_dict()
    assert audit["trace_hash"] == t.trace_hash


def test_to_audit_dict_diucp_como_string():
    t = _build()
    audit = t.to_audit_dict()
    diucp_str = audit["axis_values"]["diucp"]
    assert isinstance(diucp_str, str)
    # Must be parseable as Decimal
    Decimal(diucp_str)
