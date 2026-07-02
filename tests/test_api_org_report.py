"""
Tests de GET /api/v1/assignments/{id}/org-report

Contrato verificado:
- 200 con cohorte suficiente: métricas + 5 secciones narrativas
- cohorte insuficiente: metrics=None, narrative={} (guardia de privacidad)
- 404 assignment inexistente / 422 UUID malformado
- ningún dato individual en la respuesta (sin token, user_id, email)
- Decimal como string, sin floats
- report_prompt_version y narrative_backend presentes (auditoría)
- el LLM se parchea al fallback: sin red en los tests
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.v1.org_report import get_cases
from backend.app.core.org_metrics import AssignmentMetrics, CaseMetrics
from backend.app.db import get_db
from backend.app.main import app

ASSIGNMENT_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
AID = str(ASSIGNMENT_ID)


def _make_assignment_mock() -> MagicMock:
    a = MagicMock()
    a.id = ASSIGNMENT_ID
    a.name = "Q3 Evaluación"
    a.case_ids = ["JAN-001", "JAN-004"]
    return a


def _make_metrics(cohort_ok: bool = True) -> AssignmentMetrics:
    if not cohort_ok:
        return AssignmentMetrics(
            tokens_issued=10,
            tokens_redeemed=3,
            tokens_completed=1,
            sessions_scored=2,
            cohort_meets_minimum=False,
            cohort_min_size=5,
        )
    return AssignmentMetrics(
        tokens_issued=20,
        tokens_redeemed=15,
        tokens_completed=12,
        sessions_scored=48,
        cohort_meets_minimum=True,
        cohort_min_size=5,
        profile_distribution={"COMPROMETIDO": 12, "VERIFICA": 36},
        risk_tier_distribution={"OBSERVANT": 30, "UNCERTAIN": 18},
        verification_depth_distribution={0: 10, 2: 38},
        avg_diucp=Decimal("0.5820"),
        avg_verification_depth=Decimal("1.4800"),
        avg_action_safety=Decimal("2.1000"),
        avg_context_sensitivity=Decimal("0.6100"),
        avg_path_entropy=Decimal("1.2000"),
        avg_time_to_first_action_ms=Decimal("8400"),
        avg_time_to_decision_ms=Decimal("42500"),
        silence_gap_count=11,
        silence_gap_rate=Decimal("0.2292"),
        case_metrics=[
            CaseMetrics(
                case_id="JAN-001",
                sessions_count=24,
                profile_distribution={"COMPROMETIDO": 12, "VERIFICA": 12},
                avg_diucp=Decimal("0.4100"),
                fall_rate=Decimal("0.5000"),
                over_reaction_rate=Decimal("0"),
                silence_gap_count=5,
                silence_gap_rate=Decimal("0.2083"),
            ),
        ],
    )


def _make_mock_db() -> AsyncMock:
    mock_db = AsyncMock(spec=AsyncSession)
    mock_db.scalar = AsyncMock(return_value=_make_assignment_mock())
    return mock_db


@pytest.fixture(autouse=True)
def patch_llm():
    """Fallback determinista — sin llamadas de red en tests."""
    with patch(
        "backend.app.api.v1.org_report.generate_narrative",
        side_effect=lambda key, ctx_es, ctx_en, **_kw: (ctx_es, ctx_en),
    ):
        yield


@pytest.fixture
def client():
    mock_db = _make_mock_db()
    app.dependency_overrides[get_cases] = lambda: {}
    app.dependency_overrides[get_db] = lambda: mock_db
    with patch(
        "backend.app.api.v1.org_report.collect_assignment_metrics",
        new=AsyncMock(return_value=_make_metrics()),
    ):
        yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client_small_cohort():
    mock_db = _make_mock_db()
    app.dependency_overrides[get_cases] = lambda: {}
    app.dependency_overrides[get_db] = lambda: mock_db
    with patch(
        "backend.app.api.v1.org_report.collect_assignment_metrics",
        new=AsyncMock(return_value=_make_metrics(cohort_ok=False)),
    ):
        yield TestClient(app)
    app.dependency_overrides.clear()


class TestHappyPath:
    def test_200(self, client):
        assert client.get(f"/api/v1/assignments/{AID}/org-report").status_code == 200

    def test_five_narrative_sections(self, client):
        body = client.get(f"/api/v1/assignments/{AID}/org-report").json()
        assert set(body["narrative"].keys()) == {
            "section_1", "section_2", "section_3", "section_4", "section_5",
        }
        for section in body["narrative"].values():
            assert section["title_es"] and section["title_en"]
            assert section["content_es"] and section["content_en"]

    def test_metrics_block_present_with_rates(self, client):
        m = client.get(f"/api/v1/assignments/{AID}/org-report").json()["metrics"]
        assert m["sessions_scored"] == 48
        assert m["fall_rate"] == "0.2500"          # 12/48
        assert m["verified_rate"] == "0.7500"      # 36/48
        assert m["avg_diucp"] == "0.5820"
        assert m["silence_gap_count"] == 11
        assert m["case_metrics"][0]["case_id"] == "JAN-001"
        assert m["case_metrics"][0]["over_reaction_rate"] == "0"

    def test_audit_fields_present(self, client):
        body = client.get(f"/api/v1/assignments/{AID}/org-report").json()
        assert body["report_prompt_version"]
        assert body["narrative_backend"]
        assert body["generated_at"]
        assert body["privacy_note"]

    def test_no_floats_in_response(self, client):
        def walk(node):
            if isinstance(node, float):
                pytest.fail(f"float en la respuesta: {node}")
            if isinstance(node, dict):
                for v in node.values():
                    walk(v)
            if isinstance(node, list):
                for v in node:
                    walk(v)
        walk(client.get(f"/api/v1/assignments/{AID}/org-report").json())

    def test_no_individual_identifiers(self, client):
        import json
        raw = json.dumps(
            client.get(f"/api/v1/assignments/{AID}/org-report").json()
        ).lower()
        for marker in ("token_id", "user_id", "email"):
            assert marker not in raw


class TestPrivacyGuard:
    def test_small_cohort_returns_no_metrics_or_narrative(self, client_small_cohort):
        body = client_small_cohort.get(
            f"/api/v1/assignments/{AID}/org-report"
        ).json()
        assert body["cohort_meets_minimum"] is False
        assert body["metrics"] is None
        assert body["narrative"] == {}
        # La participación sí se ve — el HR sabe cuánto falta, no quién
        assert body["cohort_min_size"] == 5


class TestErrors:
    def test_422_bad_uuid(self, client):
        assert client.get("/api/v1/assignments/not-a-uuid/org-report").status_code == 422

    def test_404_unknown_assignment(self):
        mock_db = AsyncMock(spec=AsyncSession)
        mock_db.scalar = AsyncMock(return_value=None)
        app.dependency_overrides[get_cases] = lambda: {}
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            assert client.get(f"/api/v1/assignments/{AID}/org-report").status_code == 404
        finally:
            app.dependency_overrides.clear()
