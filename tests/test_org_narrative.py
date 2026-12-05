"""
Tests de core/org_narrative.py — capa determinista del reporte organizacional.

Contrato verificado:
- 5 secciones con claves estables section_1..section_5
- los números de las métricas aparecen textualmente (el LLM no inventa)
- lenguaje proceso-no-personas: los contextos deterministas no contienen
  ninguna palabra prohibida
- recomendaciones disparadas por umbral, con caso "todo en rango"
- sección de vectores maneja cohortes sin caídas
- privacidad: ningún contexto contiene identificadores de participante
"""
from __future__ import annotations

from decimal import Decimal

from backend.app.core.org_metrics import AssignmentMetrics, CaseMetrics, as_percent, rate
from backend.app.core.org_narrative import (
    ORG_EMPHASIS_EN,
    ORG_EMPHASIS_ES,
    ORG_FORBIDDEN_WORDS,
    build_org_sections,
)


def _metrics(**overrides) -> AssignmentMetrics:
    base = dict(
        tokens_issued=20,
        tokens_redeemed=15,
        tokens_completed=12,
        sessions_scored=48,
        cohort_meets_minimum=True,
        cohort_min_size=5,
        profile_distribution={
            "COMPROMETIDO": 12,
            "VERIFICA": 18,
            "CORRECTO_SILENCIOSO": 10,
            "SOBRE_REACCION": 5,
            "PARALISIS_OPERACIONAL": 2,
            "ACCION_NO_VERIFICADA": 1,
        },
        risk_tier_distribution={"RESILIENT": 10, "OBSERVANT": 20, "UNCERTAIN": 18},
        verification_depth_distribution={0: 10, 1: 15, 2: 13, 3: 8, 4: 2},
        avg_diucp=Decimal("0.5820"),
        avg_verification_depth=Decimal("1.4800"),
        avg_action_safety=Decimal("2.1000"),
        avg_context_sensitivity=Decimal("0.6100"),
        avg_path_entropy=Decimal("1.2000"),
        avg_time_to_first_action_ms=Decimal("8400"),
        avg_time_to_decision_ms=Decimal("42500"),
        silence_gap_count=11,
        silence_gap_rate=rate(11, 48),
        case_metrics=[
            CaseMetrics(
                case_id="JAN-001",
                sessions_count=16,
                profile_distribution={"COMPROMETIDO": 8, "VERIFICA": 8},
                avg_diucp=Decimal("0.4100"),
                fall_rate=Decimal("0.5000"),
                over_reaction_rate=Decimal("0"),
                silence_gap_count=3,
                silence_gap_rate=Decimal("0.1875"),
            ),
            CaseMetrics(
                case_id="JAN-004",
                sessions_count=16,
                profile_distribution={"SOBRE_REACCION": 5, "VERIFICA": 11},
                avg_diucp=Decimal("0.6600"),
                fall_rate=Decimal("0"),
                over_reaction_rate=Decimal("0.3125"),
                silence_gap_count=4,
                silence_gap_rate=Decimal("0.2500"),
            ),
        ],
    )
    base.update(overrides)
    return AssignmentMetrics(**base)


CASE_VECTORS = {
    "JAN-001": ["temporal", "authority"],
    "JAN-004": [],
}


def _sections(m: AssignmentMetrics | None = None):
    return build_org_sections(m or _metrics(), CASE_VECTORS, "Q3 Evaluación")


class TestStructure:
    def test_five_sections_with_stable_keys(self):
        sections = _sections()
        assert [s.key for s in sections] == [
            "section_1", "section_2", "section_3", "section_4", "section_5",
        ]

    def test_all_sections_bilingual_and_nonempty(self):
        for s in _sections():
            assert s.title_es and s.title_en
            assert len(s.context_es) > 20
            assert len(s.context_en) > 20


class TestNumbersComeFromMetrics:
    def test_summary_contains_participation_and_diucp(self):
        s1 = _sections()[0]
        assert "20" in s1.context_es          # tokens_issued
        assert "48" in s1.context_es          # sessions_scored
        assert "0.5820" in s1.context_es      # avg_diucp exacto
        assert "Q3 Evaluación" in s1.context_es
        assert "0.5820" in s1.context_en

    def test_process_patterns_contains_profile_rates(self):
        s2 = _sections()[1]
        # 12/48 = 25.0%
        assert "25.0%" in s2.context_es
        assert "COMPROMETIDO" in s2.context_es
        assert "1.4800" in s2.context_es      # avg_verification_depth
        # tiempos en segundos: 8400 ms → 8.4 s; 42500 → 42.5 s
        assert "8.4 s" in s2.context_es
        assert "42.5 s" in s2.context_en

    def test_silence_gap_contains_counts(self):
        s3 = _sections()[2]
        assert "11" in s3.context_es
        assert as_percent(rate(11, 48)) in s3.context_es

    def test_case_rates_do_not_claim_vector_effectiveness(self):
        s4 = _sections()[3]
        assert "JAN-001" in s4.context_es
        assert "50.0%" in s4.context_es
        assert "temporal" in s4.context_es
        assert "authority" in s4.context_en
        assert "JAN-004" not in s4.context_es
        assert "observed fall rates" in s4.context_en
        assert "do not isolate the effect" in s4.context_en
        assert "most effective" not in (s4.title_en + s4.context_en).lower()
        assert "efectiv" not in (s4.title_es + s4.context_es).lower()

    def test_vectors_section_without_falls(self):
        m = _metrics(case_metrics=[
            CaseMetrics(
                case_id="JAN-004",
                sessions_count=16,
                profile_distribution={"VERIFICA": 16},
                avg_diucp=Decimal("0.8000"),
                fall_rate=Decimal("0"),
                over_reaction_rate=Decimal("0"),
                silence_gap_count=0,
                silence_gap_rate=Decimal("0"),
            ),
        ])
        s4 = build_org_sections(m, CASE_VECTORS, "X")[3]
        assert "COMPROMETIDO" in s4.context_es
        assert "JAN-004" not in s4.context_es
        assert "effectiveness" not in s4.context_en
        assert "efectividad" not in s4.context_es


class TestRecommendations:
    def test_thresholds_trigger_recommendations(self):
        s5 = _sections()[4]
        # fall 25% ≥ 25% → out-of-band; silencio 22.9% ≥ 20% → canal de reporte;
        # avg_vd 1.48 < 2 → verificación interna
        assert "fuera de banda" in s5.context_es
        assert "baja fricción" in s5.context_es
        assert "1.4800" in s5.context_es
        assert "out-of-band" in s5.context_en

    def test_no_threshold_trigger_does_not_claim_validated_range(self):
        m = _metrics(
            profile_distribution={"VERIFICA": 44, "CORRECTO_SILENCIOSO": 4},
            avg_verification_depth=Decimal("2.9000"),
            silence_gap_count=4,
            silence_gap_rate=rate(4, 48),
        )
        s5 = build_org_sections(m, CASE_VECTORS, "X")[4]
        assert "umbrales configurados" in s5.context_es
        assert "configured thresholds" in s5.context_en
        assert "rangos razonables" not in s5.context_es
        assert "reasonable ranges" not in s5.context_en

    def test_recommendations_always_close_with_process_framing(self):
        s5 = _sections()[4]
        assert "no deben usarse para" in s5.context_es
        assert "individual performance" in s5.context_en


class TestNoBlameLanguage:
    def test_deterministic_contexts_have_no_forbidden_words(self):
        for s in _sections():
            text = (s.context_es + " " + s.context_en).lower()
            for word in ORG_FORBIDDEN_WORDS:
                assert word.lower() not in text, (
                    f"palabra prohibida '{word}' en {s.key}"
                )

    def test_emphasis_is_process_not_people(self):
        assert "no a capacidad individual" in ORG_EMPHASIS_ES
        assert "not individual ability" in ORG_EMPHASIS_EN

    def test_forbidden_words_cover_both_languages(self):
        assert "culpa" in ORG_FORBIDDEN_WORDS
        assert "blame" in ORG_FORBIDDEN_WORDS


class TestPrivacy:
    def test_no_participant_identifiers_in_contexts(self):
        for s in _sections():
            text = (s.context_es + " " + s.context_en).lower()
            # "tokens emitidos: N" es un contador agregado legítimo;
            # lo prohibido son identificadores individuales.
            for marker in ("token_id", "user_id", "email", "@"):
                assert marker not in text, f"marcador '{marker}' en {s.key}"
