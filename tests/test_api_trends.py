"""
Tests de GET /api/v1/insights/trends — evolución entre assignments.

Contrato verificado:
- puntos en orden cronológico, uno por assignment de la empresa
- tasas por perfil calculadas desde la distribución (Decimal como string)
- assignments sin cohorte mínima: flag en false (participación visible)
- sin datos individuales, sin floats
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.org_metrics import AssignmentMetrics
from backend.app.db import get_db
from backend.app.main import app


def _assignment(name: str, day: int) -> MagicMock:
    a = MagicMock()
    a.id = uuid.uuid4()
    a.name = name
    a.created_at = datetime(2026, 6, day, tzinfo=timezone.utc)
    return a


def _metrics(fall: int, scored: int = 40, cohort_ok: bool = True) -> AssignmentMetrics:
    if not cohort_ok:
        return AssignmentMetrics(
            tokens_issued=5, tokens_redeemed=2, tokens_completed=0,
            sessions_scored=2, cohort_meets_minimum=False, cohort_min_size=5,
        )
    return AssignmentMetrics(
        tokens_issued=20, tokens_redeemed=18, tokens_completed=15,
        sessions_scored=scored, cohort_meets_minimum=True, cohort_min_size=5,
        profile_distribution={"COMPROMETIDO": fall, "VERIFICA": scored - fall},
        avg_diucp=Decimal("0.6000"),
        avg_verification_depth=Decimal("2.1000"),
        silence_gap_count=4,
        silence_gap_rate=Decimal("0.1000"),
    )


@pytest.fixture
def client():
    a1 = _assignment("Q2 Baseline", 1)
    a2 = _assignment("Q3 Post-refuerzo", 15)

    mock_db = AsyncMock(spec=AsyncSession)
    assignments_result = MagicMock()
    assignments_result.scalars.return_value.all.return_value = [a1, a2]
    mock_db.execute = AsyncMock(return_value=assignments_result)
    app.dependency_overrides[get_db] = lambda: mock_db

    # Q2: 16/40 caídas (40%) → Q3: 8/40 (20%) — mejora
    metrics_by_call = [_metrics(fall=16), _metrics(fall=8)]
    with patch(
        "backend.app.api.v1.trends.collect_assignment_metrics",
        new=AsyncMock(side_effect=metrics_by_call),
    ):
        yield TestClient(app)
    app.dependency_overrides.clear()


class TestTrends:
    def test_200_with_chronological_points(self, client):
        body = client.get("/api/v1/insights/trends").json()
        assert body["company_assignments"] == 2
        names = [p["assignment_name"] for p in body["points"]]
        assert names == ["Q2 Baseline", "Q3 Post-refuerzo"]

    def test_fall_rate_improves_between_points(self, client):
        points = client.get("/api/v1/insights/trends").json()["points"]
        assert points[0]["fall_rate"] == "0.4000"
        assert points[1]["fall_rate"] == "0.2000"

    def test_no_floats_and_no_individual_data(self, client):
        import json
        body = client.get("/api/v1/insights/trends").json()

        def walk(node):
            if isinstance(node, float):
                pytest.fail(f"float en la respuesta: {node}")
            if isinstance(node, dict):
                for v in node.values():
                    walk(v)
            if isinstance(node, list):
                for v in node:
                    walk(v)
        walk(body)
        raw = json.dumps(body).lower()
        for marker in ("token_id", "user_id", "email"):
            assert marker not in raw

    def test_small_cohort_flagged(self):
        a = _assignment("Piloto", 1)
        mock_db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalars.return_value.all.return_value = [a]
        mock_db.execute = AsyncMock(return_value=result)
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            with patch(
                "backend.app.api.v1.trends.collect_assignment_metrics",
                new=AsyncMock(return_value=_metrics(fall=0, cohort_ok=False)),
            ):
                body = TestClient(app).get("/api/v1/insights/trends").json()
            p = body["points"][0]
            assert p["cohort_meets_minimum"] is False
            assert p["sessions_scored"] == 2
        finally:
            app.dependency_overrides.clear()
