"""
Tests for GET /api/v1/users/{user_id}/profile.

Contract verified:
- 200: user with scored sessions returns UserProfileResponse
- 404: user_id with no scored sessions
- 422: non-UUID user_id
- user_id echoed correctly in response
- total_sessions: correct count
- avg_diucp: Decimal string, "N/A" for no sessions (unreachable via 404, but guarded)
- behavioral_consistency: None when < 2 sessions, Decimal string when >= 2
- risk_tier_distribution: all 4 tiers present as keys
- behavioral_profile_distribution: all profiles present as keys
- diucp_trend: chronological list, capped at N_SESSIONS_WINDOW
- diucp_trend entries: session_id, case_id, diucp, risk_tier, started_at
- silent_system_failure_rate: Decimal string
- no floats anywhere in the response
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.main import app
from backend.app.db import get_db
from backend.app.models.session import BehavioralProfile, DecisionPath, SessionStatus
from backend.app.core.consistency import N_SESSIONS_WINDOW


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

USER_UUID = uuid.UUID("11111111-2222-3333-4444-555555555555")
USER_ID_STR = str(USER_UUID)


def _make_session(
    diucp: Decimal = Decimal("0.7000"),
    profile: BehavioralProfile = BehavioralProfile.VERIFICA,
    started_at: datetime | None = None,
    silent: bool = False,
    case_id: str = "JAN-001",
) -> MagicMock:
    s = MagicMock()
    s.id = uuid.uuid4()
    s.case_id = case_id
    s.status = SessionStatus.SCORED
    s.decision_path = DecisionPath.A
    s.verification_depth = 2
    s.action_safety = 1
    s.diucp = diucp
    s.behavioral_profile = profile
    s.silent_system_failure = silent
    s.started_at = started_at or datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    s.completed_at = None
    return s


def _make_db_returning(sessions: list) -> AsyncMock:
    mock_db = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalars.return_value.all.return_value = sessions
    mock_db.execute = AsyncMock(return_value=result)
    return mock_db


def _make_db_empty() -> AsyncMock:
    return _make_db_returning([])


def _check_no_floats(obj, path: str = "") -> None:
    if isinstance(obj, float):
        raise AssertionError(f"Float found at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_no_floats(v, f"{path}[{i}]")


@pytest.fixture
def client_one_session():
    mock_db = _make_db_returning([_make_session()])
    app.dependency_overrides[get_db] = lambda: mock_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client_two_sessions():
    sessions = [
        _make_session(diucp=Decimal("0.7000"), started_at=datetime(2026, 1, 1, tzinfo=timezone.utc)),
        _make_session(diucp=Decimal("0.8000"), started_at=datetime(2026, 2, 1, tzinfo=timezone.utc)),
    ]
    mock_db = _make_db_returning(sessions)
    app.dependency_overrides[get_db] = lambda: mock_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client_empty():
    app.dependency_overrides[get_db] = lambda: _make_db_empty()
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# HTTP status
# ---------------------------------------------------------------------------

class TestHttpStatus:
    def test_200_with_sessions(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.status_code == 200

    def test_404_no_sessions(self, client_empty):
        resp = client_empty.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.status_code == 404

    def test_422_non_uuid_user_id(self, client_empty):
        resp = client_empty.get("/api/v1/users/not-a-uuid/profile")
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Top-level fields
# ---------------------------------------------------------------------------

class TestTopLevelFields:
    def test_user_id_echoed(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.json()["user_id"] == USER_ID_STR

    def test_total_sessions_one(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.json()["total_sessions"] == 1

    def test_total_sessions_two(self, client_two_sessions):
        resp = client_two_sessions.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.json()["total_sessions"] == 2

    def test_no_floats(self, client_two_sessions):
        resp = client_two_sessions.get(f"/api/v1/users/{USER_ID_STR}/profile")
        _check_no_floats(resp.json())


# ---------------------------------------------------------------------------
# avg_diucp
# ---------------------------------------------------------------------------

class TestAvgDiucp:
    def test_avg_diucp_is_string(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        v = resp.json()["avg_diucp"]
        assert isinstance(v, str)

    def test_avg_diucp_not_float(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.json()["avg_diucp"] != "N/A"

    def test_avg_diucp_two_sessions(self, client_two_sessions):
        """avg([0.7000, 0.8000]) = 0.7500"""
        resp = client_two_sessions.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.json()["avg_diucp"] == "0.7500"


# ---------------------------------------------------------------------------
# behavioral_consistency
# ---------------------------------------------------------------------------

class TestBehavioralConsistency:
    def test_none_for_one_session(self, client_one_session):
        """< 2 sessions → behavioral_consistency = None"""
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.json()["behavioral_consistency"] is None

    def test_string_for_two_sessions(self, client_two_sessions):
        """>= 2 sessions → behavioral_consistency is a Decimal string"""
        resp = client_two_sessions.get(f"/api/v1/users/{USER_ID_STR}/profile")
        v = resp.json()["behavioral_consistency"]
        assert v is not None
        assert isinstance(v, str)
        # Must be parseable as Decimal in [0, 1]
        d = Decimal(v)
        assert Decimal("0") <= d <= Decimal("1")

    def test_window_matches_creation_path_with_null_diucp_rows(self):
        """
        Regresión: la ventana de consistency del perfil debe ser la MISMA que
        la del path de creación — las últimas N sesiones CON diucp.

        Bug histórico: el perfil cortaba las últimas N sesiones y recién
        después descartaba las de diucp NULL (filas legacy COMPLETED). Con una
        fila NULL reciente, la ventana quedaba de N-1 scores y además expulsaba
        un score viejo que el path de creación SÍ incluye → el perfil mostraba
        una consistency distinta de la que se inyecta en la próxima sesión.
        """
        from backend.app.core.consistency import compute_behavioral_consistency

        # 12 sesiones ascendentes por fecha. La #2 es un outlier (0.10) que
        # SOLO entra en la ventana correcta (últimas 10 CON diucp). La #11 es
        # legacy con diucp NULL.
        values = [
            Decimal("0.5000"), Decimal("0.1000"),  # v1, v2 (outlier)
            Decimal("0.7000"), Decimal("0.7100"), Decimal("0.7200"),
            Decimal("0.7300"), Decimal("0.7400"), Decimal("0.7500"),
            Decimal("0.7600"), Decimal("0.7700"),  # v3..v10
            None,                                   # v11 legacy sin score
            Decimal("0.8000"),                      # v12
        ]
        sessions = []
        for i, v in enumerate(values):
            s = _make_session(
                diucp=v,
                started_at=datetime(2026, 1, 1 + i, tzinfo=timezone.utc),
            )
            if v is None:
                s.status = SessionStatus.COMPLETED
            sessions.append(s)

        # Ventana correcta (= path de creación): últimas 10 no-NULL, más
        # reciente primero → [v12, v10, v9, ..., v2]. Incluye el outlier.
        scored = [v for v in values if v is not None]
        expected = compute_behavioral_consistency(list(reversed(scored[-10:])))
        # Ventana del bug: últimas 10 sesiones, descartando la NULL → 9 scores
        # sin el outlier.
        buggy_window = [v for v in values[-10:] if v is not None]
        buggy = compute_behavioral_consistency(list(reversed(buggy_window)))
        assert expected != buggy, "el fixture debe distinguir ambas ventanas"

        mock_db = _make_db_returning(sessions)
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/users/{USER_ID_STR}/profile")
            assert resp.status_code == 200
            assert resp.json()["behavioral_consistency"] == str(expected)
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# risk_tier_distribution
# ---------------------------------------------------------------------------

class TestRiskTierDistribution:
    def test_has_all_four_tiers(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        dist = resp.json()["risk_tier_distribution"]
        for tier in ("RESILIENT", "OBSERVANT", "UNCERTAIN", "REQUIRES_TRAINING"):
            assert tier in dist, f"Missing tier: {tier}"

    def test_values_are_ints(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        dist = resp.json()["risk_tier_distribution"]
        for v in dist.values():
            assert isinstance(v, int)

    def test_sum_equals_scored_sessions(self, client_two_sessions):
        """Sum of tier counts = number of sessions with diucp."""
        resp = client_two_sessions.get(f"/api/v1/users/{USER_ID_STR}/profile")
        dist = resp.json()["risk_tier_distribution"]
        assert sum(dist.values()) == 2


# ---------------------------------------------------------------------------
# behavioral_profile_distribution
# ---------------------------------------------------------------------------

class TestProfileDistribution:
    def test_has_all_profiles(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        dist = resp.json()["behavioral_profile_distribution"]
        from backend.app.models.session import BehavioralProfile
        for p in BehavioralProfile:
            assert p.value in dist, f"Missing profile: {p.value}"

    def test_values_are_ints(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        dist = resp.json()["behavioral_profile_distribution"]
        for v in dist.values():
            assert isinstance(v, int)

    def test_profile_count_correct(self):
        """VERIFICA x2 → distribution shows VERIFICA=2."""
        sessions = [
            _make_session(profile=BehavioralProfile.VERIFICA),
            _make_session(profile=BehavioralProfile.VERIFICA),
        ]
        mock_db = _make_db_returning(sessions)
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/users/{USER_ID_STR}/profile")
            dist = resp.json()["behavioral_profile_distribution"]
            assert dist["VERIFICA"] == 2
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# diucp_trend
# ---------------------------------------------------------------------------

class TestDiucpTrend:
    def test_trend_is_list(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert isinstance(resp.json()["diucp_trend"], list)

    def test_trend_entry_has_required_fields(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        entry = resp.json()["diucp_trend"][0]
        assert "session_id" in entry
        assert "case_id" in entry
        assert "diucp" in entry
        assert "risk_tier" in entry
        assert "started_at" in entry

    def test_trend_capped_at_window(self):
        """N_SESSIONS_WINDOW + 5 sessions → trend has at most N_SESSIONS_WINDOW entries."""
        sessions = [
            _make_session(
                diucp=Decimal("0.7000"),
                started_at=datetime(2026, 1, i + 1, tzinfo=timezone.utc),
            )
            for i in range(N_SESSIONS_WINDOW + 5)
        ]
        mock_db = _make_db_returning(sessions)
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/users/{USER_ID_STR}/profile")
            assert len(resp.json()["diucp_trend"]) <= N_SESSIONS_WINDOW
        finally:
            app.dependency_overrides.clear()

    def test_trend_diucp_is_string(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        entry = resp.json()["diucp_trend"][0]
        assert isinstance(entry["diucp"], str)

    def test_trend_started_at_nonempty(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        entry = resp.json()["diucp_trend"][0]
        assert entry["started_at"] != ""


# ---------------------------------------------------------------------------
# silent_system_failure_rate
# ---------------------------------------------------------------------------

class TestSilentSystemFailureRate:
    def test_rate_is_string(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert isinstance(resp.json()["silent_system_failure_rate"], str)

    def test_rate_zero_when_no_failures(self, client_one_session):
        resp = client_one_session.get(f"/api/v1/users/{USER_ID_STR}/profile")
        assert resp.json()["silent_system_failure_rate"] == "0.0000"

    def test_rate_one_when_all_failures(self):
        """All sessions with silent_system_failure=True → rate = 1.0000"""
        sessions = [
            _make_session(silent=True),
            _make_session(silent=True),
        ]
        mock_db = _make_db_returning(sessions)
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/users/{USER_ID_STR}/profile")
            assert resp.json()["silent_system_failure_rate"] == "1.0000"
        finally:
            app.dependency_overrides.clear()

    def test_rate_partial(self):
        """1 out of 2 silent failures → rate = 0.5000"""
        sessions = [_make_session(silent=True), _make_session(silent=False)]
        mock_db = _make_db_returning(sessions)
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/users/{USER_ID_STR}/profile")
            assert resp.json()["silent_system_failure_rate"] == "0.5000"
        finally:
            app.dependency_overrides.clear()
