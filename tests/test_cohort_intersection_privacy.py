"""
PoC de un hallazgo pendiente (no en SECURITY_REVIEW.md): ataque de intersección
sobre GET /assignments/{id}/org-report.

El guard de privacidad (`settings.cohort_min_size`, default 5) protege UN
reporte agregado: si `sessions_scored < cohort_min_size`, no hay métricas ni
narrativa. Pero protege por-query, no por-persona-en-el-tiempo. Nada impide
que un org_admin cree dos assignments distintos sobre la misma cohorte real
(p. ej. mismos case_ids, distribución manual de tokens) donde uno excluye a
una sola persona respecto del otro. Ambos reportes individualmente cumplen
el mínimo — pero la resta de sus distribuciones agregadas de-anonimiza al
participante excluido, exactamente como un ataque de diferenciación clásico
sobre estadísticas agregadas (k-anonimato de un solo corte, no protegido
contra queries relacionadas).

Este test:
  1. Demuestra que NADA en la API bloquea pedir los dos reportes (ambos 200,
     ambos cumplen cohort_min_size=5) — no hay dedup de cohortes entre
     assignments de la misma empresa, ni rate-limit de combinaciones.
  2. Calcula la diferencia entre las dos distribuciones agregadas y muestra
     que aísla exactamente una sesión — el perfil conductual de la persona
     excluida — a partir de dos respuestas 100% conformes al contrato de
     privacidad publicado (sin token_id, sin user_id, sin email).

Este test hoy PASA porque el ataque hoy FUNCIONA. Es intencional: documenta
el gap antes de tocar el fix (dedup de cohortes solapadas por empresa, o
ruido estadístico sobre los conteos). Cuando se implemente la mitigación,
este test debe reescribirse para afirmar que la segunda query es bloqueada
o que la diferencia deja de ser un singleton — no debe seguir pasando tal
cual está.
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.v1.org_report import get_cases
from backend.app.core.org_metrics import AssignmentMetrics
from backend.app.db import get_db
from backend.app.main import app

ASSIGNMENT_FULL = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
ASSIGNMENT_MINUS_ONE = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000002")

# Misma evaluación ("Auditoría Q3"), mismos case_ids, distribuida dos veces
# por HR: una vez a las 6 personas del equipo, otra vez a 5 de esas 6
# (excluyendo deliberadamente a una persona puntual). Ambas cohortes
# cumplen cohort_min_size=5 de forma independiente.

_FULL_TEAM_DISTRIBUTION = {
    "COMPROMETIDO": 2,
    "VERIFICA": 3,
    "CORRECTO_SILENCIOSO": 1,
}  # 6 sesiones — el equipo completo

_MINUS_ONE_DISTRIBUTION = {
    "COMPROMETIDO": 2,
    "VERIFICA": 2,
    "CORRECTO_SILENCIOSO": 1,
}  # 5 sesiones — el equipo sin la persona excluida (era VERIFICA)


def _metrics(profile_distribution: dict[str, int], sessions_scored: int) -> AssignmentMetrics:
    return AssignmentMetrics(
        tokens_issued=sessions_scored,
        tokens_redeemed=sessions_scored,
        tokens_completed=sessions_scored,
        sessions_scored=sessions_scored,
        cohort_meets_minimum=True,
        cohort_min_size=5,
        profile_distribution=profile_distribution,
    )


def _assignment_mock(assignment_id: uuid.UUID) -> MagicMock:
    a = MagicMock()
    a.id = assignment_id
    a.name = "Auditoría Q3"
    a.case_ids = ["JAN-001"]
    return a


@pytest.fixture(autouse=True)
def patch_llm():
    with patch(
        "backend.app.api.v1.org_report.generate_narrative",
        side_effect=lambda key, ctx_es, ctx_en, **_kw: (ctx_es, ctx_en),
    ):
        yield


@contextmanager
def _client_for(assignment_id: uuid.UUID, metrics: AssignmentMetrics):
    mock_db = AsyncMock(spec=AsyncSession)
    mock_db.scalar = AsyncMock(return_value=_assignment_mock(assignment_id))
    app.dependency_overrides[get_cases] = lambda: {}
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch(
            "backend.app.api.v1.org_report.collect_assignment_metrics",
            new=AsyncMock(return_value=metrics),
        ):
            yield TestClient(app)
    finally:
        # Solo lo que este helper puso — no pisar el override de
        # require_org_admin que pone el autouse fixture de conftest.py.
        app.dependency_overrides.pop(get_cases, None)
        app.dependency_overrides.pop(get_db, None)


class TestCohortIntersectionDeanonymizes:
    def test_both_overlapping_reports_are_served_without_restriction(self):
        """
        Nada en el sistema detecta ni bloquea que las dos cohortes sean casi
        idénticas (5 de 6 personas en común). Ambas queries cumplen el guard
        de privacidad de forma independiente y devuelven 200.
        """
        with _client_for(ASSIGNMENT_FULL, _metrics(_FULL_TEAM_DISTRIBUTION, 6)) as client_a:
            resp_a = client_a.get(f"/api/v1/assignments/{ASSIGNMENT_FULL}/org-report")

        with _client_for(ASSIGNMENT_MINUS_ONE, _metrics(_MINUS_ONE_DISTRIBUTION, 5)) as client_b:
            resp_b = client_b.get(f"/api/v1/assignments/{ASSIGNMENT_MINUS_ONE}/org-report")

        assert resp_a.status_code == 200
        assert resp_b.status_code == 200
        assert resp_a.json()["cohort_meets_minimum"] is True
        assert resp_b.json()["cohort_meets_minimum"] is True

    def test_difference_of_two_compliant_reports_deanonymizes_excluded_person(self):
        """
        La resta de los dos agregados (ambos "cero PII" por contrato) aísla
        exactamente una sesión, y por lo tanto el behavioral_profile exacto
        de la persona que la organización decidió excluir de la segunda
        distribución. Esto es de-anonimización de un individuo específico
        usando exclusivamente datos que el endpoint documenta como
        "agregado de cohorte, sin dato individual".
        """
        full = _FULL_TEAM_DISTRIBUTION
        minus_one = _MINUS_ONE_DISTRIBUTION

        diff = {
            profile: full.get(profile, 0) - minus_one.get(profile, 0)
            for profile in set(full) | set(minus_one)
        }
        nonzero = {p: n for p, n in diff.items() if n != 0}

        # La diferencia es un singleton: una sola sesión, un solo perfil.
        assert nonzero == {"VERIFICA": 1}
        # -> la persona excluida de ASSIGNMENT_MINUS_ONE tuvo perfil VERIFICA
        #    en JAN-001. Esa es información individual identificable por
        #    exclusión (HR sabe exactamente a quién no le mandó el segundo
        #    token), obtenida legítimamente vía dos llamadas 200 documentadas
        #    como "sin dato individual".
