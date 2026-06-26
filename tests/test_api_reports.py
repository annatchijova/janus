"""
Tests for GET /api/v1/sessions/{id}/report

Contract verified:
- 200: valid session produces structured report
- 404: unknown session_id
- 422: malformed session_id (not a UUID)
- report has exactly 5 sections (section_1 through section_5)
- each section has title_es, title_en, content_es, content_en
- diucp_summary matches stored session values
- system_notes contains behavioral_profile and engine_version
- LLM cannot alter diucp_summary (isolation contract)
- no floats in response
- report_prompt_version present (audit trail)
- confidence field present in system_notes
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.case_adapter import (
    Button, ButtonSet, CaseMetadata, DecisionBranch, JanusCase,
    LocalizedText, MaliciousIndicator, PeirceChain, SimulationEmail,
)
from backend.app.main import app
from backend.app.api.v1.reports import get_cases
from backend.app.db import get_db
from backend.app.models.session import BehavioralProfile, DecisionPath, EventType, SessionStatus, SimulationSession, SessionEvent


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

def _loc(text: str) -> LocalizedText:
    return LocalizedText(es=text, en=text)


CG_RAW = {
    "version": "1.0",
    "actor": {
        "name": "Test Actor",
        "claimed_role": "IT Admin",
        "identity_verifiable": True,
        "verification_steps": ["directorio_interno"],
    },
    "channel": {"type": "email", "trust_level": "LOW", "out_of_band_available": True},
    "urgency": {"claimed": "ALTA", "real": "FABRICADA", "pressure_vectors": []},
    "resource": {"sensitivity": "ALTA", "action_reversibility": "IRREVERSIBLE"},
    "verification": {"external_available": True, "cost_seconds": 60},
    "temporal": {"cognitive_load_context": "baseline"},
}

FIXTURE_CASE = JanusCase(
    case_id="JAN-TEST",
    slug="test-case",
    version="1.0.0",
    sha256="abc123def456789",
    category="MALICIOSO",
    difficulty="MEDIO",
    locale_primary="es",
    metadata=CaseMetadata(
        vectors=[], caie_fractures=[], mitre_ttps=[],
        carnegie_pattern="", cognitive_vulnerability="",
        neurodivergent_note=_loc(""),
    ),
    peirce_chain=PeirceChain(
        firstness=_loc("f"), secondness=_loc("s"), thirdness=_loc("t"),
    ),
    email=SimulationEmail(
        subject=_loc("Test"), body=_loc("Body"),
        from_display="Sender", from_address=_loc("s@evil.com"), role=_loc("IT"),
    ),
    malicious_indicators=MaliciousIndicator(),
    button_set=ButtonSet(
        primary=[Button(code="A", label=_loc("Click"))],
        context=[],
        decoy=[],
    ),
    decision_tree={
        "A": DecisionBranch(
            key="A", label=_loc("Click"), trigger="A",
            behavioral_profile="COMPROMETIDO", gap=None,
            consequence=_loc("Captured"), forensic_note=_loc("No verify"),
            action_safety=4,
        ),
    },
    report_emphasis=_loc("Verify"),
    context_graph_raw=CG_RAW,
)

FIXTURE_REGISTRY = {"JAN-TEST": FIXTURE_CASE}

SESSION_ID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")


def _make_session_mock(
    diucp: str = "0.3500",
    profile: BehavioralProfile = BehavioralProfile.COMPROMETIDO,
    silent_failure: bool = False,
    verification_depth: int = 0,
    action_safety: int = 4,
    context_sensitivity: str = "0.5000",
    engine_version: str = "1.0.0",
) -> MagicMock:
    """Build a mock SimulationSession (not a real ORM instance)."""
    s = MagicMock()
    s.id = SESSION_ID
    s.case_id = "JAN-TEST"
    s.case_hash = "abc123def456789"
    s.verification_depth = verification_depth
    s.action_safety = action_safety
    s.context_sensitivity = Decimal(context_sensitivity)
    s.behavioral_consistency = None
    s.silent_system_failure = silent_failure
    s.diucp = Decimal(diucp)
    s.behavioral_profile = profile
    s.path_entropy = Decimal("0")
    s.hesitation_count = 0
    s.channel_switch_count = 0
    s.context_retrievals = 0
    s.decoy_interaction = False
    s.time_to_first_action_ms = None
    s.time_to_decision_ms = None
    s.engine_version = engine_version
    s.decision_path = DecisionPath.A
    s.status = SessionStatus.SCORED  # required by state machine guard
    return s


def _make_mock_db(session_mock=None, events=None):
    """
    Mock AsyncSession that returns session_mock on SELECT SimulationSession
    and events on SELECT SessionEvent.
    """
    if session_mock is None:
        session_mock = _make_session_mock()
    if events is None:
        events = []

    mock_db = AsyncMock(spec=AsyncSession)

    # Responses for the two execute() calls in get_session_report:
    # First call → session, second call → events
    session_result = MagicMock()
    session_result.scalar_one_or_none.return_value = session_mock

    events_result = MagicMock()
    events_result.scalars.return_value.all.return_value = events

    mock_db.execute = AsyncMock(side_effect=[session_result, events_result])
    return mock_db


# ---------------------------------------------------------------------------
# Test client
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def patch_llm():
    """
    Patch generate_narrative to the deterministic fallback for all report tests.

    Prevents network calls to Ollama/Claude during the test suite.
    The reports tests verify structure and contract, not LLM narrative quality.
    """
    with patch(
        "backend.app.api.v1.reports.generate_narrative",
        side_effect=lambda section_key, context_es, context_en, **_kw: (context_es, context_en),
    ):
        yield


@pytest.fixture
def client():
    mock_db = _make_mock_db()
    app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
    app.dependency_overrides[get_db] = lambda: mock_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client_with_db(request):
    """Parameterizable client that accepts a pre-built mock_db."""
    mock_db = request.param
    app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
    app.dependency_overrides[get_db] = lambda: mock_db
    yield TestClient(app)
    app.dependency_overrides.clear()


SID = str(SESSION_ID)


# ---------------------------------------------------------------------------
# Tests — basic contract
# ---------------------------------------------------------------------------

class TestReportFound:
    def test_200_valid_session(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        assert resp.status_code == 200

    def test_session_id_in_response(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        assert resp.json()["session_id"] == SID

    def test_five_sections_present(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        report = resp.json()["report"]
        # Stable contract: exactly 5 sections (section_1=summary, section_5=development)
        for i in range(1, 6):
            assert f"section_{i}" in report, f"section_{i} missing"
        assert len(report) == 5, f"Expected 5 sections, got {len(report)}: {list(report.keys())}"
        # section_1 is always summary, section_5 is always development direction
        assert "Resumen" in report["section_1"]["title_es"] or "resumen" in report["section_1"]["title_es"].lower()
        assert report["section_5"]["title_en"] == "Development direction"

    def test_each_section_has_required_fields(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        report = resp.json()["report"]
        for key, section in report.items():
            assert "title_es" in section, f"{key}: missing title_es"
            assert "title_en" in section, f"{key}: missing title_en"
            assert "content_es" in section, f"{key}: missing content_es"
            assert "content_en" in section, f"{key}: missing content_en"

    def test_sections_not_empty(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        report = resp.json()["report"]
        for key, section in report.items():
            assert section["content_es"], f"{key}: content_es is empty"
            assert section["content_en"], f"{key}: content_en is empty"

    def test_diucp_summary_present(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        summary = resp.json()["diucp_summary"]
        assert "verification_depth" in summary
        assert "action_safety" in summary
        assert "context_sensitivity" in summary
        assert "diucp" in summary
        assert "risk_tier" in summary

    def test_system_notes_present(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        notes = resp.json()["system_notes"]
        assert "silent_system_failure" in notes
        assert "behavioral_profile" in notes
        assert "confidence" in notes
        assert "engine_version" in notes
        assert "report_prompt_version" in notes

    def test_behavioral_profile_in_response(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        profile = resp.json()["behavioral_profile"]
        valid_profiles = {p.value for p in BehavioralProfile}
        assert profile in valid_profiles

    def test_no_floats_in_response(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        def _check(obj, path=""):
            if isinstance(obj, float):
                raise AssertionError(f"Float at {path}: {obj}")
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    _check(v, f"{path}.{k}")
            elif isinstance(obj, list):
                for i, v in enumerate(obj):
                    _check(v, f"{path}[{i}]")
        _check(resp.json())

    def test_diucp_summary_values_are_strings(self, client):
        """Decimal values serialized as strings — not floats."""
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        summary = resp.json()["diucp_summary"]
        assert isinstance(summary["diucp"], str)
        assert isinstance(summary["context_sensitivity"], str)
        Decimal(summary["diucp"])
        Decimal(summary["context_sensitivity"])


class TestReportNotFound:
    def test_404_unknown_session(self):
        unknown_id = str(uuid.uuid4())
        mock_db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        mock_db.execute = AsyncMock(return_value=result)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{unknown_id}/report")
            assert resp.status_code == 404
        finally:
            app.dependency_overrides.clear()

    def test_404_detail_contains_session_id(self):
        unknown_id = str(uuid.uuid4())
        mock_db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        mock_db.execute = AsyncMock(return_value=result)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{unknown_id}/report")
            assert unknown_id in resp.json()["detail"]
        finally:
            app.dependency_overrides.clear()


class TestReportInvalidInput:
    def test_422_malformed_session_id(self):
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        try:
            client = TestClient(app)
            resp = client.post("/api/v1/sessions/not-a-uuid/report")
            assert resp.status_code == 422
        finally:
            app.dependency_overrides.clear()


class TestReportScoringIsolation:
    """
    The LLM stub cannot alter diucp_summary or behavioral_profile.
    These values come from the stored session, not from LLM output.
    """

    def test_diucp_matches_stored_session(self):
        session = _make_session_mock(diucp="0.2500", verification_depth=0, action_safety=4)
        mock_db = _make_mock_db(session_mock=session)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{SID}/report")
            assert resp.json()["diucp_summary"]["diucp"] == "0.2500"
        finally:
            app.dependency_overrides.clear()

    def test_behavioral_profile_matches_stored(self):
        session = _make_session_mock(profile=BehavioralProfile.VERIFICA)
        mock_db = _make_mock_db(session_mock=session)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{SID}/report")
            assert resp.json()["behavioral_profile"] == "VERIFICA"
        finally:
            app.dependency_overrides.clear()

    def test_silent_failure_propagates_to_summary(self):
        session = _make_session_mock(silent_failure=True)
        mock_db = _make_mock_db(session_mock=session)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{SID}/report")
            assert resp.json()["system_notes"]["silent_system_failure"] is True
        finally:
            app.dependency_overrides.clear()

    def test_engine_version_propagates(self):
        session = _make_session_mock(engine_version="1.0.0")
        mock_db = _make_mock_db(session_mock=session)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{SID}/report")
            assert resp.json()["system_notes"]["engine_version"] == "1.0.0"
        finally:
            app.dependency_overrides.clear()

    def test_report_prompt_version_is_pinned(self, client):
        """report_prompt_version must not be empty — it pins the LLM prompt."""
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        pv = resp.json()["system_notes"]["report_prompt_version"]
        assert pv and len(pv) > 0

    def test_risk_tier_in_summary(self, client):
        resp = client.post(f"/api/v1/sessions/{SID}/report")
        tier = resp.json()["diucp_summary"]["risk_tier"]
        assert tier in {"RESILIENT", "OBSERVANT", "UNCERTAIN", "REQUIRES_TRAINING"}


class TestReportConfidence:
    def test_confidence_high_with_events(self):
        """confidence=high when session has ≥ 3 events."""
        events = [
            _make_event(EventType.HOVER_LINK, 500),
            _make_event(EventType.CHANNEL_SWITCH, 3000),
            _make_event(EventType.DECISION_SUBMIT, 9000),
        ]
        session = _make_session_mock()
        mock_db = _make_mock_db(session_mock=session, events=events)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{SID}/report")
            assert resp.json()["system_notes"]["confidence"] == "high"
        finally:
            app.dependency_overrides.clear()

    def test_confidence_low_with_few_events(self):
        """confidence=low when session has < 3 events."""
        events = [_make_event(EventType.HOVER_LINK, 500)]
        session = _make_session_mock()
        mock_db = _make_mock_db(session_mock=session, events=events)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{SID}/report")
            assert resp.json()["system_notes"]["confidence"] == "low"
        finally:
            app.dependency_overrides.clear()


def _make_event(event_type: EventType, offset_ms: int) -> MagicMock:
    ev = MagicMock()
    ev.event_type = event_type
    ev.offset_ms = offset_ms
    ev.payload = {}
    return ev
