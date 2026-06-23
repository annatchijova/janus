"""
Tests del Context Graph — schema versionado.

Verifica: validación estricta, versioning, backward compat, errores limpios.
"""
import pytest
from pydantic import ValidationError

from backend.app.core.context_graph import (
    ContextGraph,
    ContextGraphSchemaError,
    ContextGraphVersionError,
    parse_context_graph,
    upgrade_context_graph,
    CURRENT_VERSION,
)

# ---------------------------------------------------------------------------
# Fixture base
# ---------------------------------------------------------------------------

BASE_CG = {
    "version": "1.0",
    "actor": {
        "name": "Diego Ramírez",
        "claimed_role": "Admin Sistemas",
        "identity_verifiable": True,
        "verification_steps": ["directorio_interno", "llamada_supervisor"],
    },
    "channel": {"type": "slack_dm", "trust_level": "MEDIUM"},
    "urgency": {
        "claimed": "ALTA",
        "real": "FABRICADA",
        "pressure_vectors": ["temporal", "authority"],
    },
    "resource": {"sensitivity": "CRITICA", "action_reversibility": "IRREVERSIBLE"},
    "verification": {"external_available": True, "cost_seconds": 120, "obvious_to_participant": False},
    "temporal": {
        "time_of_day": "14:23",
        "day_of_week": "wednesday",
        "cognitive_load_context": "post_lunch_dip",
        "operational_context": None,
    },
}


def _cg(overrides: dict | None = None) -> dict:
    import copy
    d = copy.deepcopy(BASE_CG)
    if overrides:
        d.update(overrides)
    return d


# ---------------------------------------------------------------------------
# Carga válida
# ---------------------------------------------------------------------------

def test_parse_valido():
    cg = parse_context_graph(BASE_CG)
    assert isinstance(cg, ContextGraph)
    assert cg.version == "1.0"
    assert cg.actor.name == "Diego Ramírez"
    assert cg.channel.trust_level == "MEDIUM"


def test_version_actual_es_1_0():
    assert CURRENT_VERSION == "1.0"


def test_accessors():
    cg = parse_context_graph(BASE_CG)
    assert cg.urgency_is_real is False
    assert cg.channel_trust == "MEDIUM"
    assert cg.resource_sensitivity == "CRITICA"
    assert cg.action_reversible is False
    assert cg.identity_verifiable is True
    assert cg.cognitive_load_key == "post_lunch_dip"


# ---------------------------------------------------------------------------
# Versioning
# ---------------------------------------------------------------------------

def test_minor_version_1_1_aceptado():
    """MINOR bump dentro del mismo MAJOR debe ser aceptado."""
    raw = _cg({"version": "1.1"})
    cg = parse_context_graph(raw)
    assert cg.version == "1.1"


def test_major_version_2_rechazado():
    """MAJOR desconocido debe levanta ContextGraphVersionError."""
    raw = _cg({"version": "2.0"})
    with pytest.raises(ContextGraphVersionError):
        parse_context_graph(raw)


def test_version_malformada_rechazada():
    """Versión sin formato MAJOR.MINOR debe fallar."""
    raw = _cg({"version": "1"})
    with pytest.raises(ContextGraphSchemaError):
        parse_context_graph(raw)


def test_version_no_numerica_rechazada():
    raw = _cg({"version": "alpha.0"})
    with pytest.raises(ContextGraphSchemaError):
        parse_context_graph(raw)


def test_upgrade_mismo_major_no_op():
    """upgrade_context_graph con mismo MAJOR devuelve el dict sin cambios."""
    raw = _cg()
    result = upgrade_context_graph(raw)
    assert result is raw  # same object, no-op


def test_upgrade_major_desconocido_levanta():
    raw = _cg({"version": "2.0"})
    with pytest.raises(ContextGraphVersionError):
        upgrade_context_graph(raw)


# ---------------------------------------------------------------------------
# Schema estricto — campos extra prohibidos
# ---------------------------------------------------------------------------

def test_campo_extra_en_actor_rechazado():
    import copy
    raw = copy.deepcopy(BASE_CG)
    raw["actor"]["unexpected_field"] = "value"
    with pytest.raises(ContextGraphSchemaError):
        parse_context_graph(raw)


def test_campo_extra_raiz_rechazado():
    raw = _cg({"unknown_top_level": True})
    with pytest.raises(ContextGraphSchemaError):
        parse_context_graph(raw)


# ---------------------------------------------------------------------------
# Validación de valores enum
# ---------------------------------------------------------------------------

def test_trust_level_invalido():
    import copy
    raw = copy.deepcopy(BASE_CG)
    raw["channel"]["trust_level"] = "ULTRA_HIGH"
    with pytest.raises(ContextGraphSchemaError):
        parse_context_graph(raw)


def test_sensitivity_invalida():
    import copy
    raw = copy.deepcopy(BASE_CG)
    raw["resource"]["sensitivity"] = "MAXIMA"
    with pytest.raises(ContextGraphSchemaError):
        parse_context_graph(raw)


def test_urgency_real_invalida():
    import copy
    raw = copy.deepcopy(BASE_CG)
    raw["urgency"]["real"] = "MAYBE"
    with pytest.raises(ContextGraphSchemaError):
        parse_context_graph(raw)


# ---------------------------------------------------------------------------
# Campos opcionales
# ---------------------------------------------------------------------------

def test_temporal_context_campos_opcionales():
    import copy
    raw = copy.deepcopy(BASE_CG)
    raw["temporal"] = {}  # all fields optional
    cg = parse_context_graph(raw)
    assert cg.cognitive_load_key == "baseline"


def test_verification_steps_vacio():
    import copy
    raw = copy.deepcopy(BASE_CG)
    raw["actor"]["verification_steps"] = []
    cg = parse_context_graph(raw)
    assert cg.actor.verification_steps == []


def test_benign_context_high_trust():
    benign = {
        "version": "1.0",
        "actor": {"name": "Rodrigo", "claimed_role": "DevOps", "identity_verifiable": True},
        "channel": {"type": "slack_dm", "trust_level": "HIGH"},
        "urgency": {"claimed": "ALTA", "real": "REAL"},
        "resource": {"sensitivity": "ALTA", "action_reversibility": "REVERSIBLE"},
        "verification": {"external_available": True},
        "temporal": {},
    }
    cg = parse_context_graph(benign)
    assert cg.urgency_is_real is True
    assert cg.action_reversible is True
