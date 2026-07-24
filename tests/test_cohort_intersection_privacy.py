"""
Regresión del hallazgo pendiente #3 (ataque de intersección sobre reportes
agregados — ver conversación de la security review, no listado en
SECURITY_REVIEW.md): cohort_min_size protege UNA query, no una persona en
el tiempo. Dos assignments con cohortes que difieren en un participante
permitían de-anonimizarlo por resta de los agregados, ambos "conformes" al
guard de privacidad — dos llamadas 200, cero token_id/user_id/email en
cualquiera de las dos, y aun así una persona específica quedaba
identificada por exclusión.

Fix: core/cohort_privacy.py + assignment_metrics.py.collect_assignment_metrics
ahora registra (upsert) el conjunto de session_ids de cada cohorte liberada
por assignment, y antes de liberar una cohorte nueva la compara contra las
de OTROS assignments de la misma empresa — si la diferencia simétrica es
chica (pero no vacía), bloquea el release (privacy_hold=True, metrics
vacíos) en vez de servirlo.

Estos tests ejercitan collect_assignment_metrics de punta a punta (con un
AsyncSession mockeado que despacha por el SQL compilado, mismo patrón que
tests/test_session_tenant_isolation.py) para probar que el bloqueo ocurre
en el punto real donde se decide qué se libera — no solo en el cálculo
matemático puro (eso lo cubre tests/test_cohort_privacy.py).
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects.postgresql.dml import Insert as PgInsert

from backend.app.api.v1.assignment_metrics import collect_assignment_metrics
from backend.app.config import settings

COMPANY_ID = uuid.uuid4()
ASSIGNMENT_FULL = uuid.uuid4()
ASSIGNMENT_MINUS_ONE = uuid.uuid4()

# 6 sesiones ya scoreadas para "todo el equipo".
FULL_TEAM_SESSION_IDS = [uuid.uuid4() for _ in range(6)]
# Las mismas 6 menos una — HR excluyó deliberadamente a una persona.
MINUS_ONE_SESSION_IDS = FULL_TEAM_SESSION_IDS[:-1]


def _make_db(*, session_ids: list[uuid.UUID], prior_releases: list[tuple[uuid.UUID, list[str]]]):
    """
    AsyncSession falso que despacha por el SQL compilado — sin DB real.
    Solo modela lo que collect_assignment_metrics necesita: conteos de
    tokens/sesiones, la lista de session_ids de la cohorte actual, las
    liberaciones previas de la empresa, y (si no se bloquea) el upsert +
    las queries de distribución posteriores, que acá vuelven vacías —
    no son el objeto de este test, eso ya está cubierto por
    tests/test_api_org_report.py con AssignmentMetrics mockeado directo.
    """
    calls = {"insert": 0, "commit": 0}
    n = len(session_ids)

    async def _scalar(stmt, *a, **k):
        text = str(stmt).lower()
        if "redeemed_at" in text:
            return n
        if "completed_at" in text:
            return n
        if "count(simulation_tokens" in text:
            return n
        if "count(simulation_sessions" in text:
            return n
        return 0  # silence_gap_count u otros escalares no relevantes acá

    async def _execute(stmt, *a, **k):
        result = MagicMock()
        if isinstance(stmt, PgInsert):
            calls["insert"] += 1
            return result

        text = str(stmt).lower()
        if text.startswith("select simulation_sessions.id"):
            result.scalars.return_value.all.return_value = list(session_ids)
            return result
        if "released_cohort_reports" in text and "select" in text.split("\n")[0]:
            result.all.return_value = [
                SimpleNamespace(assignment_id=aid, session_ids=sids)
                for aid, sids in prior_releases
            ]
            return result

        # profile_rows / tier_rows / vd_rows / avg_row / case_rows — no son
        # el objeto de este test; solo deben existir para no romper el flujo
        # cuando NO se bloquea el release.
        result.all.return_value = []
        result.one.return_value = SimpleNamespace(
            diucp=None, vd=None, asafe=None, csens=None, entropy=None,
            tffa=None, ttd=None,
        )
        return result

    db = AsyncMock()
    db.scalar = AsyncMock(side_effect=_scalar)
    db.execute = AsyncMock(side_effect=_execute)

    async def _commit():
        calls["commit"] += 1

    db.commit = AsyncMock(side_effect=_commit)
    return db, calls


@pytest.fixture(autouse=True)
def _cohort_min(monkeypatch):
    monkeypatch.setattr(settings, "cohort_min_size", 5)


class TestFirstReleaseSucceeds:
    async def test_full_team_report_is_released_and_persisted(self):
        db, calls = _make_db(session_ids=FULL_TEAM_SESSION_IDS, prior_releases=[])

        m = await collect_assignment_metrics(db, ASSIGNMENT_FULL, COMPANY_ID)

        assert m.cohort_meets_minimum is True
        assert m.privacy_hold is False
        assert calls["insert"] == 1   # se registró como la última cohorte liberada
        assert calls["commit"] == 1


class TestSecondOverlappingReleaseIsBlocked:
    async def test_minus_one_report_is_blocked_after_full_team_was_released(self):
        # ASSIGNMENT_FULL ya liberó su cohorte de 6 (simulamos la fila que
        # habría quedado persistida en el test anterior).
        prior = [(ASSIGNMENT_FULL, [str(s) for s in FULL_TEAM_SESSION_IDS])]
        db, calls = _make_db(session_ids=MINUS_ONE_SESSION_IDS, prior_releases=prior)

        m = await collect_assignment_metrics(db, ASSIGNMENT_MINUS_ONE, COMPANY_ID)

        # Esto es lo que antes del fix NO pasaba: la cohorte casi-idéntica
        # (difiere en 1, menos que cohort_min_size=5) se bloquea en vez de
        # liberarse — ninguna de las dos personas queda identificable por
        # resta porque el segundo reporte nunca sale con métricas.
        assert m.privacy_hold is True
        assert m.cohort_meets_minimum is True  # el mínimo SÍ se cumplía
        assert m.profile_distribution == {}     # sin métricas, igual que cohorte chica
        assert str(ASSIGNMENT_FULL) in (m.privacy_hold_reason or "")
        assert calls["insert"] == 0   # el estado bloqueado no se consolida
        assert calls["commit"] == 0

    async def test_report_with_large_enough_difference_is_not_blocked(self):
        # Un assignment sin relación real (0 sesiones en común) no debe
        # bloquearse solo por existir otra cohorte previa en la empresa.
        unrelated_session_ids = [uuid.uuid4() for _ in range(6)]
        prior = [(ASSIGNMENT_FULL, [str(s) for s in FULL_TEAM_SESSION_IDS])]
        db, calls = _make_db(session_ids=unrelated_session_ids, prior_releases=prior)

        m = await collect_assignment_metrics(db, uuid.uuid4(), COMPANY_ID)

        assert m.privacy_hold is False
        assert calls["insert"] == 1
