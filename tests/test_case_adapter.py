"""
Tests del adaptador de casos.
Verifica que JAN-001 carga correctamente y que los invariantes se cumplen.
"""
import hashlib
import json
from pathlib import Path
from decimal import Decimal

import pytest

from backend.app.core.case_adapter import (
    load_case,
    load_cases_dir,
    CaseIntegrityError,
    CaseSchemaError,
    JanusCase,
)

CASES_DIR = Path(__file__).parent.parent / "cases"
JAN_001 = CASES_DIR / "JAN-001_alex_1750.json"


# ---------------------------------------------------------------------------
# Carga básica
# ---------------------------------------------------------------------------

def test_jan001_carga():
    case = load_case(JAN_001)
    assert case.case_id == "JAN-001"
    assert case.slug == "alex_1750"
    assert case.category == "MALICIOSO"


def test_jan001_hash_valido():
    """El hash almacenado debe coincidir con el contenido."""
    raw = json.loads(JAN_001.read_text())
    canonical = {k: v for k, v in raw.items() if k != "sha256"}
    expected = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    assert raw["sha256"] == expected


def test_hash_invalido_falla_loud(tmp_path):
    """Un caso con hash alterado debe levantar CaseIntegrityError."""
    raw = json.loads(JAN_001.read_text())
    raw["sha256"] = "hash_falso_inyectado"
    tampered = tmp_path / "JAN-001_tampered.json"
    tampered.write_text(json.dumps(raw))
    with pytest.raises(CaseIntegrityError):
        load_case(tampered)


def test_schema_incompleto_falla(tmp_path):
    """Un caso sin campos requeridos debe levantar CaseSchemaError."""
    minimal = {"case_id": "JAN-TEST", "sha256": "PENDING_VALIDATION"}
    path = tmp_path / "JAN-TEST.json"
    path.write_text(json.dumps(minimal))
    with pytest.raises(CaseSchemaError):
        load_case(path)


# ---------------------------------------------------------------------------
# Contenido de JAN-001
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def jan001() -> JanusCase:
    return load_case(JAN_001)


def test_peirce_chain_bilingue(jan001):
    assert "17:50" in jan001.peirce_chain.firstness.es
    assert "17:50" in jan001.peirce_chain.firstness.en
    assert len(jan001.peirce_chain.thirdness.es) > 50
    assert len(jan001.peirce_chain.thirdness.en) > 50


def test_email_bilingue(jan001):
    assert "Matías" in jan001.email.body.es
    assert "Matías" in jan001.email.body.en
    assert jan001.email.subject.es != jan001.email.subject.en


def test_domain_spoofed(jan001):
    assert jan001.malicious_indicators.domain_spoofed is not None
    spoofed = jan001.malicious_indicators.domain_spoofed
    assert spoofed["displayed"] == "notion-workspace-apps.com"
    assert spoofed["legitimate"] == "notion.so"


def test_button_set_minimo(jan001):
    total = len(jan001.button_set.all_buttons())
    # Mínimo 5 (para no telegrafiar la respuesta), máximo 12.
    # Casos BAJO: 5-7. Casos MEDIO/ALTO: hasta 12.
    # El límite real es lo que la UI puede mostrar sin abrumar.
    assert 5 <= total <= 12, f"El caso tiene {total} botones, rango esperado 5-12"


def test_context_buttons_tienen_reveals(jan001):
    for btn in jan001.button_set.context:
        assert btn.reveals is not None, f"Botón de contexto {btn.code} sin campo 'reveals'"


def test_decoy_buttons_tienen_why(jan001):
    for btn in jan001.button_set.decoy:
        assert btn.why_decoy is not None, f"Botón decoy {btn.code} sin campo 'why_decoy'"


# ---------------------------------------------------------------------------
# Árbol de decisión
# ---------------------------------------------------------------------------

def test_decision_tree_tiene_ramas(jan001):
    assert len(jan001.decision_tree) >= 4


def test_existe_rama_comprometido(jan001):
    comprometidos = jan001.branches_by_profile("COMPROMETIDO")
    assert len(comprometidos) >= 1, "Debe haber al menos una rama COMPROMETIDO"


def test_existe_rama_correcto_silencioso(jan001):
    silenciosos = jan001.branches_by_profile("CORRECTO_SILENCIOSO")
    assert len(silenciosos) >= 1, "Debe haber al menos una rama CORRECTO_SILENCIOSO"


def test_existe_rama_verifica(jan001):
    verifica = jan001.branches_by_profile("VERIFICA")
    assert len(verifica) >= 1, "Debe haber al menos una rama VERIFICA"


def test_ramas_tienen_forensic_note(jan001):
    for key, branch in jan001.decision_tree.items():
        assert branch.forensic_note.es, f"Rama {key} sin forensic_note en español"
        assert branch.forensic_note.en, f"Rama {key} sin forensic_note en inglés"


# ---------------------------------------------------------------------------
# Invariantes de tipos (no floats)
# ---------------------------------------------------------------------------

def test_no_floats_en_json_raw():
    """El JSON del caso no debe contener floats en ningún nivel."""
    def check_no_floats(obj, path="root"):
        if isinstance(obj, float):
            raise AssertionError(f"Float encontrado en {path}: {obj}. Usar string o int.")
        elif isinstance(obj, dict):
            for k, v in obj.items():
                check_no_floats(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                check_no_floats(v, f"{path}[{i}]")

    raw = json.loads(JAN_001.read_text())
    check_no_floats(raw)


# ---------------------------------------------------------------------------
# load_cases_dir
# ---------------------------------------------------------------------------

def test_load_cases_dir():
    cases = load_cases_dir(CASES_DIR)
    assert "JAN-001" in cases
    assert isinstance(cases["JAN-001"], JanusCase)


# ---------------------------------------------------------------------------
# Validación directory-wide — todos los casos del directorio
# ---------------------------------------------------------------------------

def _all_case_files():
    return sorted(CASES_DIR.glob("JAN-*.json"))


@pytest.mark.parametrize("case_path", _all_case_files(), ids=lambda p: p.stem)
def test_caso_carga_sin_error(case_path):
    """load_case no debe lanzar excepciones (valida hash + schema)."""
    load_case(case_path)


@pytest.mark.parametrize("case_path", _all_case_files(), ids=lambda p: p.stem)
def test_caso_sin_floats(case_path):
    """Ningún caso debe contener floats en el JSON."""
    def check_no_floats(obj, path="root"):
        if isinstance(obj, float):
            raise AssertionError(f"Float en {path}: {obj}. Usar string o int.")
        elif isinstance(obj, dict):
            for k, v in obj.items():
                check_no_floats(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                check_no_floats(v, f"{path}[{i}]")

    check_no_floats(json.loads(case_path.read_text()))


@pytest.mark.parametrize("case_path", _all_case_files(), ids=lambda p: p.stem)
def test_caso_decision_tree(case_path):
    """Cada caso debe tener al menos una rama con forensic_note bilingüe."""
    case = load_case(case_path)
    assert len(case.decision_tree) >= 1, f"{case.case_id}: decision_tree vacío"
    for key, branch in case.decision_tree.items():
        assert branch.forensic_note.es, f"{case.case_id} rama {key}: forensic_note.es vacío"
        assert branch.forensic_note.en, f"{case.case_id} rama {key}: forensic_note.en vacío"


@pytest.mark.parametrize("case_path", _all_case_files(), ids=lambda p: p.stem)
def test_caso_button_set(case_path):
    """Cada caso debe tener entre 5 y 12 botones; context con reveals; decoy con why_decoy."""
    case = load_case(case_path)
    total = len(case.button_set.all_buttons())
    assert 5 <= total <= 12, f"{case.case_id}: {total} botones (esperado 5-12)"
    for btn in case.button_set.context:
        assert btn.reveals is not None, f"{case.case_id}: botón contexto {btn.code} sin reveals"
    for btn in case.button_set.decoy:
        assert btn.why_decoy is not None, f"{case.case_id}: botón decoy {btn.code} sin why_decoy"


@pytest.mark.parametrize("case_path", _all_case_files(), ids=lambda p: p.stem)
def test_caso_forbidden_words(case_path):
    """forbidden_words debe ser lista de strings no vacía."""
    raw = json.loads(case_path.read_text())
    fw = raw.get("report_config", {}).get("forbidden_words")
    case_id = raw.get("case_id", case_path.stem)
    assert isinstance(fw, list), f"{case_id}: forbidden_words no es lista"
    assert len(fw) > 0, f"{case_id}: forbidden_words está vacío"
    for word in fw:
        assert isinstance(word, str), f"{case_id}: forbidden_words contiene no-string: {word!r}"
