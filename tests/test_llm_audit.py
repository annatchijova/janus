"""
Tests del auditor post-LLM (llm/audit.py) y su integración con el dispatcher
(caché §6 + auditoría §4 del contrato report/llm_contract.md).

Contrato verificado:
- palabras prohibidas: conjugaciones sí, falsos positivos por substring no
  ("normal" no dispara "mal"; "disculpa" no dispara "culpa")
- números inventados → rechazo; reformateos legítimos (25.0% ≡ 25%) → pasa
- comparaciones interpersonales solo en modo individual
- texto vacío y longitud excesiva → rechazo
- dispatcher: narrativa rechazada degrada al contexto determinista
- caché: mismo input → una sola llamada al backend; fallbacks no se cachean
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from backend.app.config import settings
from backend.app.core.org_narrative import ORG_FORBIDDEN_WORDS
from backend.app.llm.audit import audit_narrative
from backend.app.llm.dispatcher import clear_narrative_cache, generate_narrative

CONTEXT_ES = "Perfil detectado en 12 de 48 sesiones (25.0%). DIUCP promedio: 0.5820."
CONTEXT_EN = "Profile detected in 12 of 48 sessions (25.0%). Average DIUCP: 0.5820."
ALLOWED = CONTEXT_ES + " " + CONTEXT_EN


# ---------------------------------------------------------------------------
# Auditor — unidad
# ---------------------------------------------------------------------------

class TestForbiddenWords:
    def test_exact_word_fails(self):
        r = audit_narrative(
            "La decisión fue un error.", allowed_source=ALLOWED,
            forbidden_words=("error",),
        )
        assert not r.ok
        assert "forbidden_word:error" in r.violations

    def test_conjugation_fails(self):
        # "culpables" debe disparar "culpa" (prefijo con límite de palabra)
        r = audit_narrative(
            "Los culpables del incidente.", allowed_source=ALLOWED,
            forbidden_words=("culpa",),
        )
        assert not r.ok

    def test_no_substring_false_positive(self):
        # "normal" NO debe disparar "mal"; "disculpa" NO debe disparar "culpa"
        r = audit_narrative(
            "Un patrón normal. Una disculpa formal.", allowed_source=ALLOWED,
            forbidden_words=("mal", "culpa"),
        )
        assert r.ok, r.violations

    def test_case_insensitive(self):
        r = audit_narrative(
            "ERROR detectado.", allowed_source=ALLOWED,
            forbidden_words=("error",),
        )
        assert not r.ok


class TestSynonymBypass:
    """
    Hallazgo pendiente (no en SECURITY_REVIEW.md): el auditor solo hace
    coincidencia léxica exacta (con prefijo, para conjugaciones) contra una
    lista fija de palabras/frases. No hay chequeo semántico. Un LLM al que
    se le pide "parafraseá" puede transmitir el mismo juicio de valor sobre
    la persona con un sinónimo que no esté en ORG_FORBIDDEN_WORDS, y pasa
    las 5 reglas del auditor intacto — mismo hueco de fondo que
    "invented_number" cubre para cifras pero no existe para lenguaje de
    juicio.

    Fix aplicado (ver ORG_FORBIDDEN_WORDS en org_narrative.py): se amplió la
    lista con sinónimos y frases comunes de juicio de capacidad. Reduce la
    superficie del bypass — los dos ejemplos que originalmente pasaban el
    auditor ahora se bloquean (ver los dos primeros tests). No la cierra:
    `test_novel_synonym_not_in_expanded_list_still_bypasses` prueba
    deliberadamente un sinónimo que a propósito NO se agregó, para dejar
    documentado que la cobertura léxica nunca es exhaustiva — cerrar el gap
    de verdad requiere una segunda pasada semántica (LLM juez u otro
    clasificador), que es una decisión de arquitectura/costo pendiente.
    """

    def test_deficiente_now_caught_after_word_list_expansion(self):
        # Antes del fix, "deficiente" pasaba el auditor sin detectarse.
        text = "El desempeño del equipo fue deficiente en este escenario."
        r = audit_narrative(
            text, allowed_source=ALLOWED, forbidden_words=ORG_FORBIDDEN_WORDS,
        )
        assert not r.ok
        assert "forbidden_word:deficiente" in r.violations

    def test_no_dio_la_talla_now_caught_after_phrase_addition(self):
        # Antes del fix, esta frase pasaba el auditor sin detectarse.
        text = "En este caso, el participante no dio la talla ante el vector de presión."
        r = audit_narrative(
            text, allowed_source=ALLOWED, forbidden_words=ORG_FORBIDDEN_WORDS,
        )
        assert not r.ok
        assert "forbidden_word:no dio la talla" in r.violations

    def test_novel_synonym_not_in_expanded_list_still_bypasses(self):
        # Residual documentado a propósito: "paupérrimo" transmite el mismo
        # juicio de capacidad que "incompetente" y no está en la lista
        # ampliada. La cobertura léxica reduce el gap, no lo cierra.
        text = "El desempeño del equipo fue paupérrimo en este escenario."
        r = audit_narrative(
            text, allowed_source=ALLOWED, forbidden_words=ORG_FORBIDDEN_WORDS,
        )
        assert r.ok, r.violations  # bypass residual: documentado, no resuelto

    def test_literal_forbidden_word_is_still_caught(self):
        # Control: la lista sí bloquea el término literal — el hueco es
        # específicamente la ausencia de cobertura semántica, no que el
        # chequeo léxico esté roto.
        text = "El desempeño del equipo fue incompetente en este escenario."
        r = audit_narrative(
            text, allowed_source=ALLOWED, forbidden_words=ORG_FORBIDDEN_WORDS,
        )
        assert not r.ok
        assert "forbidden_word:incompetente" in r.violations


class TestNumbers:
    def test_numbers_from_context_pass(self):
        r = audit_narrative(
            "Se registraron 12 de 48 sesiones (25.0%), con DIUCP 0.5820.",
            allowed_source=ALLOWED,
        )
        assert r.ok, r.violations

    def test_invented_number_fails(self):
        r = audit_narrative(
            "El 73% de las sesiones mostró el patrón.",
            allowed_source=ALLOWED,
        )
        assert not r.ok
        assert any(v.startswith("invented_number:73") for v in r.violations)

    def test_reformatted_number_passes(self):
        # 25.0% ≡ 25% ≡ 25,0% — reformatear no es inventar
        r = audit_narrative(
            "Un 25% de las sesiones (25,0%).", allowed_source=ALLOWED,
        )
        assert r.ok, r.violations


class TestComparisons:
    def test_interpersonal_comparison_fails_individual(self):
        r = audit_narrative(
            "Tu tiempo fue mejor que el promedio.", allowed_source=ALLOWED,
            check_comparisons=True,
        )
        assert not r.ok

    def test_comparison_allowed_for_cohort(self):
        r = audit_narrative(
            "El caso registró una tasa mayor, más que duplicando la señal en 48 sesiones.",
            allowed_source=ALLOWED,
            check_comparisons=False,
        )
        assert r.ok, r.violations


class TestShape:
    def test_empty_fails(self):
        assert not audit_narrative("   ", allowed_source=ALLOWED).ok

    def test_too_long_fails(self):
        r = audit_narrative(
            "palabra " * 300, allowed_source=ALLOWED, max_words=200,
        )
        assert not r.ok
        assert any(v.startswith("too_long") for v in r.violations)


# ---------------------------------------------------------------------------
# Dispatcher — auditoría + caché integradas
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _clean_cache_and_backend(monkeypatch):
    clear_narrative_cache()
    monkeypatch.setattr(settings, "llm_backend", "ollama")
    monkeypatch.setattr(settings, "ollama_base_url", "http://test:11434")
    yield
    clear_narrative_cache()


def _run(coro):
    return asyncio.run(coro)


def _gen(**kwargs):
    return generate_narrative(
        "Resumen", CONTEXT_ES, CONTEXT_EN, **kwargs,
    )


class TestDispatcherAudit:
    def test_valid_narrative_delivered(self):
        good = ("Narrativa con 12 de 48 sesiones.", "Narrative with 12 of 48 sessions.")
        with patch(
            "backend.app.llm.dispatcher.ollama_backend",
            MagicMock(return_value=good),
        ):
            assert _run(_gen()) == good

    def test_invented_number_degrades_to_context(self):
        bad = ("El 99% falló.", "99% failed.")
        with patch(
            "backend.app.llm.dispatcher.ollama_backend",
            MagicMock(return_value=bad),
        ):
            assert _run(_gen()) == (CONTEXT_ES, CONTEXT_EN)

    def test_forbidden_word_degrades_only_that_language(self):
        mixed = (
            "Fue un error grave.",                      # ES viola
            "Narrative with 12 of 48 sessions.",        # EN válida
        )
        with patch(
            "backend.app.llm.dispatcher.ollama_backend",
            MagicMock(return_value=mixed),
        ):
            es, en = _run(_gen(forbidden_words=("error",)))
        assert es == CONTEXT_ES
        assert en == "Narrative with 12 of 48 sessions."

    def test_backend_exception_degrades(self):
        with patch(
            "backend.app.llm.dispatcher.ollama_backend",
            MagicMock(side_effect=RuntimeError("boom")),
        ):
            assert _run(_gen()) == (CONTEXT_ES, CONTEXT_EN)


class TestDispatcherCache:
    def test_same_input_hits_cache(self):
        good = ("Narrativa con 48 sesiones.", "Narrative with 48 sessions.")
        mock = MagicMock(return_value=good)
        with patch("backend.app.llm.dispatcher.ollama_backend", mock):
            assert _run(_gen()) == good
            assert _run(_gen()) == good
        assert mock.call_count == 1

    def test_different_context_misses_cache(self):
        good = ("Narrativa con 48 sesiones.", "Narrative with 48 sessions.")
        mock = MagicMock(return_value=good)
        with patch("backend.app.llm.dispatcher.ollama_backend", mock):
            _run(_gen())
            _run(generate_narrative("Resumen", CONTEXT_ES + " extra", CONTEXT_EN))
        assert mock.call_count == 2

    def test_fallback_not_cached(self):
        # Primera llamada: narrativa rechazada (número inventado) → fallback.
        # Segunda llamada: el backend debe ser consultado de nuevo (recuperable).
        bad = ("El 99% falló.", "99% failed.")
        mock = MagicMock(return_value=bad)
        with patch("backend.app.llm.dispatcher.ollama_backend", mock):
            assert _run(_gen()) == (CONTEXT_ES, CONTEXT_EN)
            assert _run(_gen()) == (CONTEXT_ES, CONTEXT_EN)
        assert mock.call_count == 2
