"""
Tests for GET /api/v1/companies/{company_id}/insights.

Contract verified:
- 200: valid company UUID returns insights
- 422: non-UUID company_id
- session_count matches number of mocked sessions
- cohort_valid=True when session_count >= cohort_min_size (5)
- distribution_risk_tier has all four tiers
- behavioral_profile_matrix contains all BehavioralProfile values
- silent_system_failure_rate is a string parseable as Decimal
- verification_depth_histogram has 5 entries (depths 0-4)
- action_safety_risk_curve has 5 entries (values 0-4)
- avg_diucp is a string
- primary_gap_es and primary_gap_en are non-empty strings
- no floats in response
- empty cohort returns 200 with session_count=0 and cohort_valid=False
- cohort below min_size (3 < 5) returns cohort_valid=False
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.main import app
from backend.app.db import get_db
from backend.app.api.v1.clerk_auth import require_org_admin
from backend.app.models.company import Company
from backend.app.models.session import BehavioralProfile, SessionStatus, SimulationSession


# ---------------------------------------------------------------------------
# Shared constants
# ---------------------------------------------------------------------------

COMPANY_ID = str(uuid.uuid4())
_COMPANY_UUID = uuid.UUID(COMPANY_ID)


def _mock_company() -> Company:
    """Mock Company con id=COMPANY_ID para el IDOR check."""
    c = MagicMock(spec=Company)
    c.id = _COMPANY_UUID
    c.is_active = True  # vestigial — kept for any code still reading it
    c.status = "active"  # the actual gate clerk_auth.py checks now
    return c


# ---------------------------------------------------------------------------
# Mock builders
# ---------------------------------------------------------------------------

def _make_session(
    diucp: str = "0.7000",
    profile: BehavioralProfile = BehavioralProfile.VERIFICA,
    verification_depth: int = 3,
    action_safety: int = 0,
    silent_failure: bool = False,
) -> MagicMock:
    s = MagicMock()
    s.id = uuid.uuid4()
    s.diucp = Decimal(diucp)
    s.behavioral_profile = profile
    s.verification_depth = verification_depth
    s.action_safety = action_safety
    s.silent_system_failure = silent_failure
    return s


def _make_mock_db(sessions_list: list) -> AsyncMock:
    mock_db = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalars.return_value.all.return_value = sessions_list
    mock_db.execute = AsyncMock(return_value=result)
    return mock_db


# ---------------------------------------------------------------------------
# No-float helper
# ---------------------------------------------------------------------------

def _check_no_floats(obj, path: str = "") -> None:
    if isinstance(obj, float):
        raise AssertionError(f"Float found at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_no_floats(v, f"{path}[{i}]")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client_with_sessions():
    """Client with 5 mocked sessions (meets cohort_min_size=5)."""
    sessions = [
        _make_session(
            diucp="0.8000",
            profile=BehavioralProfile.VERIFICA,
            verification_depth=3,
            action_safety=0,
        ),
        _make_session(
            diucp="0.6500",
            profile=BehavioralProfile.ACCION_NO_VERIFICADA,
            verification_depth=1,
            action_safety=2,
        ),
        _make_session(
            diucp="0.3000",
            profile=BehavioralProfile.COMPROMETIDO,
            verification_depth=0,
            action_safety=4,
            silent_failure=False,
        ),
        _make_session(
            diucp="0.5000",
            profile=BehavioralProfile.CORRECTO_SILENCIOSO,
            verification_depth=2,
            action_safety=1,
            silent_failure=True,
        ),
        _make_session(
            diucp="0.4500",
            profile=BehavioralProfile.VERIFICA,
            verification_depth=2,
            action_safety=0,
        ),
    ]
    mock_db = _make_mock_db(sessions)
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[require_org_admin] = lambda: _mock_company()
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client_empty():
    """Client with 0 sessions."""
    mock_db = _make_mock_db([])
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[require_org_admin] = lambda: _mock_company()
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client_below_min():
    """Client with 3 sessions (below cohort_min_size=5)."""
    sessions = [
        _make_session(diucp="0.8000", profile=BehavioralProfile.VERIFICA, verification_depth=3),
        _make_session(diucp="0.5000", profile=BehavioralProfile.COMPROMETIDO, verification_depth=0, action_safety=4),
        _make_session(diucp="0.6000", profile=BehavioralProfile.ACCION_NO_VERIFICADA, verification_depth=1, action_safety=2),
    ]
    mock_db = _make_mock_db(sessions)
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[require_org_admin] = lambda: _mock_company()
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Tests — basic contract
# ---------------------------------------------------------------------------

class TestCompanyInsights:
    def test_200_valid_company(self, client_with_sessions):
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        assert resp.status_code == 200

    def test_422_invalid_company_id(self, client_with_sessions):
        """Non-UUID company_id must produce 422."""
        resp = client_with_sessions.get("/api/v1/companies/not-a-uuid/insights")
        assert resp.status_code == 422

    def test_session_count_correct(self, client_with_sessions):
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        assert resp.json()["session_count"] == 5

    def test_cohort_valid_when_enough_sessions(self, client_with_sessions):
        """With 5 sessions and cohort_min_size=5, cohort_valid must be True."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        assert resp.json()["cohort_valid"] is True

    def test_distribution_risk_tier_present(self, client_with_sessions):
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        dist = resp.json()["distribution_risk_tier"]
        assert "RESILIENT" in dist
        assert "OBSERVANT" in dist
        assert "UNCERTAIN" in dist
        assert "REQUIRES_TRAINING" in dist

    def test_behavioral_profile_matrix_present(self, client_with_sessions):
        """All BehavioralProfile enum values must appear as keys in the matrix."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        matrix = resp.json()["behavioral_profile_matrix"]
        for profile in BehavioralProfile:
            assert profile.value in matrix, (
                f"BehavioralProfile '{profile.value}' missing from behavioral_profile_matrix"
            )

    def test_silent_failure_rate_is_string_decimal(self, client_with_sessions):
        """silent_system_failure_rate must be a string parseable as Decimal."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        rate = resp.json()["silent_system_failure_rate"]
        # Must not raise InvalidOperation
        Decimal(rate)

    def test_verification_depth_histogram_length_5(self, client_with_sessions):
        """verification_depth_histogram has 5 entries (depths 0 through 4)."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        hist = resp.json()["verification_depth_histogram"]
        assert len(hist) == 5

    def test_action_safety_risk_curve_length_5(self, client_with_sessions):
        """action_safety_risk_curve has 5 entries (values 0 through 4)."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        curve = resp.json()["action_safety_risk_curve"]
        assert len(curve) == 5

    def test_avg_diucp_is_string(self, client_with_sessions):
        """avg_diucp must be a string (Decimal serialized, not float)."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        avg = resp.json()["avg_diucp"]
        assert isinstance(avg, str), f"avg_diucp is not a str: {type(avg)}"

    def test_primary_gap_es_present(self, client_with_sessions):
        """primary_gap_es must be a non-empty string."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        gap_es = resp.json()["primary_gap_es"]
        assert isinstance(gap_es, str) and len(gap_es) > 0

    def test_primary_gap_en_present(self, client_with_sessions):
        """primary_gap_en must be a non-empty string."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        gap_en = resp.json()["primary_gap_en"]
        assert isinstance(gap_en, str) and len(gap_en) > 0

    def test_no_floats_in_response(self, client_with_sessions):
        """The full API response must contain no Python float values."""
        resp = client_with_sessions.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        _check_no_floats(resp.json())


# ---------------------------------------------------------------------------
# Tests — edge cases
# ---------------------------------------------------------------------------

class TestCompanyInsightsEdgeCases:
    def test_empty_cohort_returns_200(self, client_empty):
        """With 0 sessions, endpoint returns 200."""
        resp = client_empty.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        assert resp.status_code == 200

    def test_empty_cohort_session_count_zero(self, client_empty):
        resp = client_empty.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        assert resp.json()["session_count"] == 0

    def test_empty_cohort_cohort_valid_false(self, client_empty):
        resp = client_empty.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        assert resp.json()["cohort_valid"] is False

    def test_below_cohort_size_cohort_valid_false(self, client_below_min):
        """With 3 sessions (< cohort_min_size=5), cohort_valid must be False."""
        resp = client_below_min.get(f"/api/v1/companies/{COMPANY_ID}/insights")
        assert resp.status_code == 200
        assert resp.json()["cohort_valid"] is False
