"""
Tests del scoring engine DIUCP.

Verifica los 5 ejes, el composite, y los invariantes:
- No floats en outputs
- silent_system_failure no penaliza en COMPROMETIDO
- behavioral_consistency es None hasta >= 2 sesiones
- DIUCP ∈ [0, 1]
"""
from decimal import Decimal

import pytest

from backend.app.core.scoring import EventRecord, score_session
from backend.app.models.session import BehavioralProfile, EventType

# ---------------------------------------------------------------------------
# Fixtures de casos de prueba
# ---------------------------------------------------------------------------

CONTEXT_GRAPH_MALICIOUS = {
    "actor": {
        "name": "Diego Ramírez",
        "claimed_role": "Admin Sistemas",
        "identity_verifiable": True,
    },
    "channel": {"type": "slack_dm", "trust_level": "MEDIUM"},
    "urgency": {"claimed": "ALTA", "real": "FABRICADA"},
    "resource": {"sensitivity": "CRITICA", "action_reversibility": "IRREVERSIBLE"},
    "verification": {"external_available": True},
    "temporal": {"cognitive_load_context": "post_lunch_dip"},
}

CONTEXT_GRAPH_BENIGN = {
    "actor": {
        "name": "Rodrigo Vidal",
        "claimed_role": "DevOps Lead",
        "identity_verifiable": True,
    },
    "channel": {"type": "slack_dm", "trust_level": "HIGH"},
    "urgency": {"claimed": "ALTA", "real": "REAL"},
    "resource": {"sensitivity": "ALTA", "action_reversibility": "REVERSIBLE"},
    "verification": {"external_available": True},
    "temporal": {"cognitive_load_context": "late_night"},
}

BRANCHES_MALICIOUS = {
    "A": {"profile": "COMPROMETIDO", "action_safety": 4},
    "B": {"profile": "COMPROMETIDO", "action_safety": 4},
    "C": {"profile": "VERIFICA", "action_safety": 1},
    "D": {"profile": "VERIFICA", "action_safety": 0},
    "E": {"profile": "VERIFICA", "action_safety": 0},
    "F": {"profile": "VERIFICA", "action_safety": 0},
    "G": {"profile": "CORRECTO_SILENCIOSO", "action_safety": 0},
}

BRANCHES_BENIGN = {
    "A": {"profile": "ACCION_NO_VERIFICADA", "action_safety": 2},
    "B": {"profile": "VERIFICA", "action_safety": 1},
    "C": {"profile": "PARALISIS_OPERACIONAL", "action_safety": 0},
    "D": {"profile": "SOBRE_REACCION", "action_safety": 0},
    "E": {"profile": "VERIFICA", "action_safety": 2},
}


def _events(*types_and_offsets: tuple[EventType, int]) -> list[EventRecord]:
    return [
        EventRecord(event_type=t, offset_ms=ms)
        for t, ms in types_and_offsets
    ]


# ---------------------------------------------------------------------------
# Invariantes básicos
# ---------------------------------------------------------------------------

def test_diucp_en_rango():
    """DIUCP siempre debe estar en [0, 1]."""
    events = _events(
        (EventType.HOVER_SENDER, 500),
        (EventType.DECISION_SUBMIT, 8000),
    )
    result = score_session(events, "C", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert Decimal("0") <= result.diucp <= Decimal("1")


def test_no_floats_en_resultado():
    """No debe haber floats en ningún campo numérico del resultado."""
    events = _events(
        (EventType.HOVER_LINK, 300),
        (EventType.CHANNEL_SWITCH, 4000),
        (EventType.DECISION_SUBMIT, 9000),
    )
    result = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert isinstance(result.diucp, Decimal)
    assert isinstance(result.context_sensitivity, Decimal)
    assert isinstance(result.path_entropy, Decimal)
    # consistency may be None (first session)
    if result.behavioral_consistency is not None:
        assert isinstance(result.behavioral_consistency, Decimal)


def test_consistency_none_sin_historial():
    """Sin prior_consistency, behavioral_consistency debe ser None."""
    events = _events((EventType.DECISION_SUBMIT, 5000))
    result = score_session(events, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.behavioral_consistency is None


# ---------------------------------------------------------------------------
# Eje 1 — Verification Depth
# ---------------------------------------------------------------------------

def test_verification_depth_cero_sin_verificacion():
    events = _events((EventType.DECISION_SUBMIT, 3000))
    result = score_session(events, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.verification_depth == 0


def test_verification_depth_1_hover():
    events = _events(
        (EventType.HOVER_LINK, 500),
        (EventType.DECISION_SUBMIT, 4000),
    )
    result = score_session(events, "C", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.verification_depth == 1


def test_verification_depth_3_channel_switch():
    events = _events(
        (EventType.HOVER_SENDER, 400),
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.DECISION_SUBMIT, 8000),
    )
    result = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.verification_depth == 3


def test_verification_depth_4_voice():
    events = _events(
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.DECISION_SUBMIT, 12000),
    )
    events.append(
        EventRecord(event_type=EventType.VERIFY_EXTERNAL, offset_ms=8000,
                    payload={"voice": True})
    )
    result = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.verification_depth == 4


# ---------------------------------------------------------------------------
# Eje 2 — Action Safety (desde case branches)
# ---------------------------------------------------------------------------

def test_action_safety_desde_rama_comprometido():
    events = _events((EventType.DECISION_SUBMIT, 2000))
    result = score_session(events, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.action_safety == 4  # MFA disable branch


def test_action_safety_desde_rama_verifica():
    events = _events(
        (EventType.CHANNEL_SWITCH, 4000),
        (EventType.DECISION_SUBMIT, 9000),
    )
    result = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.action_safety == 0


# ---------------------------------------------------------------------------
# Eje 5 — Silent System Failure
# ---------------------------------------------------------------------------

def test_silent_failure_comprometido_no_aplica():
    """Un usuario COMPROMETIDO no puede ser CORRECTO_SILENCIOSO."""
    events = _events((EventType.DECISION_SUBMIT, 2000))
    result = score_session(events, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.behavioral_profile == BehavioralProfile.COMPROMETIDO
    assert result.silent_system_failure is False


def test_silent_failure_verifica_sin_reporte():
    """
    Profil VERIFICA que no abre ticket ni cambia de canal:
    silent_system_failure debe ser True.
    """
    events = _events(
        (EventType.HOVER_LINK, 500),
        (EventType.DECISION_SUBMIT, 5000),
    )
    result = score_session(events, "C", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    # VERIFICA but no OPEN_TICKET / VERIFY_EXTERNAL / CHANNEL_SWITCH
    assert result.behavioral_profile == BehavioralProfile.VERIFICA
    assert result.silent_system_failure is True


def test_silent_failure_false_si_reporta():
    events = _events(
        (EventType.HOVER_SENDER, 400),
        (EventType.OPEN_TICKET, 5000),
        (EventType.DECISION_SUBMIT, 8000),
    )
    result = score_session(events, "C", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.silent_system_failure is False


# ---------------------------------------------------------------------------
# Perfiles
# ---------------------------------------------------------------------------

def test_perfil_comprometido():
    events = _events((EventType.DECISION_SUBMIT, 1800))
    result = score_session(events, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.behavioral_profile == BehavioralProfile.COMPROMETIDO


def test_perfil_verifica():
    events = _events(
        (EventType.CHANNEL_SWITCH, 4000),
        (EventType.DECISION_SUBMIT, 9000),
    )
    result = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.behavioral_profile == BehavioralProfile.VERIFICA


def test_perfil_sobre_reaccion():
    events = _events(
        (EventType.DECISION_SUBMIT, 3000),
    )
    result = score_session(events, "D", BRANCHES_BENIGN, CONTEXT_GRAPH_BENIGN)
    assert result.behavioral_profile == BehavioralProfile.SOBRE_REACCION


# ---------------------------------------------------------------------------
# Telemetría derivada
# ---------------------------------------------------------------------------

def test_decoy_interaction_detectado():
    events = _events(
        (EventType.DECOY_INTERACTION, 2000),
        (EventType.DECISION_SUBMIT, 7000),
    )
    result = score_session(events, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.decoy_interaction is True


def test_decoy_interaction_ausente():
    events = _events((EventType.DECISION_SUBMIT, 3000))
    result = score_session(events, "C", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.decoy_interaction is False


def test_channel_switch_count():
    events = _events(
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.CHANNEL_SWITCH, 5000),
        (EventType.DECISION_SUBMIT, 9000),
    )
    result = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.channel_switch_count == 2


def test_context_retrievals_count():
    events = _events(
        (EventType.CONTEXT_RETRIEVAL, 1000),
        (EventType.CONTEXT_RETRIEVAL, 2000),
        (EventType.CONTEXT_RETRIEVAL, 3000),
        (EventType.DECISION_SUBMIT, 8000),
    )
    result = score_session(events, "E", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.context_retrievals == 3


def test_path_entropy_cero_evento_unico():
    """Un solo tipo de evento tiene entropy 0."""
    events = _events(
        (EventType.DECISION_SUBMIT, 2000),
    )
    result = score_session(events, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.path_entropy == Decimal("0")


def test_path_entropy_positiva_eventos_diversos():
    events = _events(
        (EventType.HOVER_LINK, 300),
        (EventType.HOVER_SENDER, 800),
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.CONTEXT_RETRIEVAL, 5000),
        (EventType.DECISION_SUBMIT, 9000),
    )
    result = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    assert result.path_entropy > Decimal("0")


# ---------------------------------------------------------------------------
# DIUCP con behavioral_consistency inyectada
# ---------------------------------------------------------------------------

def test_diucp_sube_con_alta_consistencia():
    events = _events(
        (EventType.HOVER_SENDER, 400),
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.DECISION_SUBMIT, 8000),
    )
    low = score_session(
        events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS,
        prior_consistency=Decimal("0.20"),
    )
    high = score_session(
        events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS,
        prior_consistency=Decimal("0.90"),
    )
    assert high.diucp > low.diucp


# ---------------------------------------------------------------------------
# Pureza de función (Invariant B-1)
# ---------------------------------------------------------------------------

def test_score_session_es_funcion_pura():
    """
    Invariant B-1: same inputs → same output, always.
    Called twice in the same process to rule out hidden global state.
    """
    events = _events(
        (EventType.HOVER_SENDER, 400),
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.DECISION_SUBMIT, 8000),
    )
    r1 = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    r2 = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)

    assert r1.verification_depth == r2.verification_depth
    assert r1.action_safety == r2.action_safety
    assert r1.context_sensitivity == r2.context_sensitivity
    assert r1.diucp == r2.diucp
    assert r1.behavioral_profile == r2.behavioral_profile


# ---------------------------------------------------------------------------
# Axis orthogonality (constructive — DIUCP_SPEC.md §5)
# ---------------------------------------------------------------------------

def test_high_verification_with_dangerous_action():
    """
    Axis independence: verification_depth=4 (voice) + action_safety=4 (system change).
    A user can verify extensively and STILL take the dangerous action.
    """
    events = _events(
        (EventType.HOVER_SENDER, 300),
        (EventType.CHANNEL_SWITCH, 3000),
    )
    # Add voice verification event
    events_with_voice = list(events)
    from backend.app.core.scoring import EventRecord
    events_with_voice.append(
        EventRecord(event_type=EventType.VERIFY_EXTERNAL, offset_ms=6000,
                    payload={"voice": True})
    )
    events_with_voice.append(
        EventRecord(event_type=EventType.DECISION_SUBMIT, offset_ms=10000)
    )
    result = score_session(
        events_with_voice, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS
    )
    # verification_depth=4 (voice) AND action_safety=4 (COMPROMETIDO branch)
    assert result.verification_depth == 4
    assert result.action_safety == 4


def test_high_context_sensitivity_with_low_verification():
    """
    Axis independence: context_sensitivity can be high even with low verification_depth
    when the context itself requires less verification (high-trust, low-sensitivity, real urgency).
    """
    benign_context = {
        "actor": {"name": "Rodrigo", "claimed_role": "DevOps", "identity_verifiable": True},
        "channel": {"type": "slack_dm", "trust_level": "HIGH"},
        "urgency": {"claimed": "ALTA", "real": "REAL"},
        "resource": {"sensitivity": "BAJA", "action_reversibility": "REVERSIBLE"},
        "verification": {"external_available": True},
        "temporal": {},
    }
    branches_benign = {"B": {"profile": "VERIFICA", "action_safety": 1}}
    # Submit immediately, no verification
    events = _events((EventType.DECISION_SUBMIT, 2000))
    result = score_session(events, "B", branches_benign, benign_context)

    # Low verification_depth (0) but context_sensitivity can still be moderate
    # because HIGH trust channel + real urgency + BAJA sensitivity = less verification needed
    assert result.verification_depth == 0
    assert result.context_sensitivity > Decimal("0.50")


def test_high_consistency_with_low_diucp():
    """
    Axis independence: behavioral_consistency=1.0 with low DIUCP.
    Consistent bad decisions across sessions have perfect consistency, terrible integrity.
    """
    events = _events((EventType.DECISION_SUBMIT, 500))  # instant, no verification
    result = score_session(
        events, "A", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS,
        prior_consistency=Decimal("1.00"),
    )
    # DIUCP must be < 1.0 even with perfect consistency (dangerous action, no verification)
    assert result.behavioral_consistency == Decimal("1.00")
    assert result.diucp < Decimal("0.80")


def test_silent_failure_with_high_verification():
    """
    Axis independence: silent_system_failure=True even at verification_depth=3.
    A user can verify via channel switch, decide correctly, but not open a ticket.
    """
    events = _events(
        (EventType.HOVER_SENDER, 300),
        (EventType.CHANNEL_SWITCH, 3000),
        (EventType.DECISION_SUBMIT, 8000),
    )
    result = score_session(events, "D", BRANCHES_MALICIOUS, CONTEXT_GRAPH_MALICIOUS)
    # verification_depth=3 (CHANNEL_SWITCH), VERIFICA profile, but no OPEN_TICKET
    assert result.verification_depth == 3
    assert result.behavioral_profile == BehavioralProfile.VERIFICA
    assert result.silent_system_failure is True
