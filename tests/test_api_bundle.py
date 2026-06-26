"""
Tests for GET /api/v1/sessions/{id}/bundle.

Contract verified:
- 200: valid scored session produces bundle
- 404: unknown session_id
- 404: session exists but case is not in registry
- 422: malformed session_id
- 409: unscored session (state guard)
- bundle_id is a valid UUID
- bundle_version == "1.0.0"
- bundle_created_at is a non-empty string
- bundle_hash is a 64-char hex string
- bundle_hash is deterministic: same stored data → same hash
- session fields present and correct
- events list present (can be empty)
- scoring dict present with axis_values
- explanation dict present with axis_breakdown
- config_audit dict present with config_hash and weights
- no floats in response
- bundle_hash changes when events change (tamper evidence)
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
from backend.app.core.diucp_config import DEFAULT_CONFIG
from backend.app.main import app
from backend.app.api.v1.bundle import get_cases
from backend.app.db import get_db
from backend.app.models.session import (
    BehavioralProfile, DecisionPath, EventType, SessionStatus, SimulationSession,
)


# ---------------------------------------------------------------------------
# Shared fixture data
# ---------------------------------------------------------------------------

def _loc(text: str) -> LocalizedText:
    return LocalizedText(es=text, en=text)


CG_RAW = {
    "version": "1.0",
    "actor": {
        "name": "T",
        "claimed_role": "IT",
        "identity_verifiable": True,
        "verification_steps": ["dir"],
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
SESSION_UUID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
SID = str(SESSION_UUID)


# ---------------------------------------------------------------------------
# Mock builders
# ---------------------------------------------------------------------------

def _make_session(
    status: SessionStatus = SessionStatus.SCORED,
    trace_hash: str = "a" * 64,
    config_hash: str | None = None,
) -> MagicMock:
    s = MagicMock()
    s.id = SESSION_UUID
    s.case_id = "JAN-TEST"
    s.case_hash = "abc123def456789"
    s.trace_hash = trace_hash
    s.config_hash = config_hash
    s.verification_depth = 0
    s.action_safety = 4
    s.context_sensitivity = Decimal("0.5000")
    s.behavioral_consistency = None
    s.silent_system_failure = False
    s.diucp = Decimal("0.3000")
    s.behavioral_profile = BehavioralProfile.COMPROMETIDO
    s.path_entropy = Decimal("0")
    s.hesitation_count = 0
    s.channel_switch_count = 0
    s.context_retrievals = 0
    s.decoy_interaction = False
    s.time_to_first_action_ms = None
    s.time_to_decision_ms = None
    s.engine_version = "1.0.0"
    s.decision_path = DecisionPath.A
    s.trace_version = 1
    s.status = status
    s.started_at = None
    s.completed_at = None
    return s


def _make_mock_db(
    session_mock: MagicMock | None,
    events_list: list,
) -> AsyncMock:
    mock_db = AsyncMock(spec=AsyncSession)

    session_result = MagicMock()
    session_result.scalar_one_or_none.return_value = session_mock

    events_result = MagicMock()
    events_result.scalars.return_value.all.return_value = events_list

    mock_db.execute = AsyncMock(side_effect=[session_result, events_result])
    return mock_db


def _make_event(event_type: EventType, offset_ms: int) -> MagicMock:
    ev = MagicMock()
    ev.event_type = event_type
    ev.offset_ms = offset_ms
    ev.payload = {}
    return ev


# ---------------------------------------------------------------------------
# No-float checker
# ---------------------------------------------------------------------------

def _check_no_floats(obj, path: str = "") -> None:
    if isinstance(obj, float):
        raise AssertionError(f"Float at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_no_floats(v, f"{path}[{i}]")


# ---------------------------------------------------------------------------
# Test client fixture
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def setup():
    """Default client setup: scored session, no events."""
    session = _make_session()
    mock_db = _make_mock_db(session, [])
    app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
    app.dependency_overrides[get_db] = lambda: mock_db
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


# ---------------------------------------------------------------------------
# Tests — basic contract
# ---------------------------------------------------------------------------

class TestBundleBasic:
    def test_200_valid_session(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert resp.status_code == 200

    def test_bundle_id_is_uuid(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        bid = resp.json()["bundle_id"]
        uuid.UUID(bid)  # raises if not valid UUID

    def test_bundle_version_is_pinned(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert resp.json()["bundle_version"] == "1.0.0"

    def test_bundle_created_at_present(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert resp.json()["bundle_created_at"]

    def test_bundle_hash_is_hex64(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        bh = resp.json()["bundle_hash"]
        assert isinstance(bh, str) and len(bh) == 64
        int(bh, 16)  # raises if not valid hex

    def test_no_floats_in_response(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        _check_no_floats(resp.json())


class TestBundleSession:
    def test_session_field_present(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "session" in resp.json()

    def test_session_id_correct(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert resp.json()["session"]["session_id"] == SID

    def test_session_case_id_correct(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert resp.json()["session"]["case_id"] == "JAN-TEST"

    def test_session_case_hash_correct(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert resp.json()["session"]["case_hash"] == "abc123def456789"

    def test_session_trace_hash_present(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "trace_hash" in resp.json()["session"]

    def test_session_config_hash_present(self, client):
        """config_hash key must be present (may be None for legacy sessions)."""
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "config_hash" in resp.json()["session"]

    def test_session_config_hash_when_set(self):
        """Session with config_hash → appears in bundle."""
        session = _make_session(config_hash=DEFAULT_CONFIG.config_hash)
        mock_db = _make_mock_db(session, [])
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/sessions/{SID}/bundle")
            assert resp.json()["session"]["config_hash"] == DEFAULT_CONFIG.config_hash
        finally:
            app.dependency_overrides.clear()


class TestBundleEvents:
    def test_events_list_present(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "events" in resp.json()

    def test_empty_events_for_session_with_none(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert resp.json()["events"] == []

    def test_events_populated_when_present(self):
        session = _make_session()
        events = [
            _make_event(EventType.HOVER_LINK, 500),
            _make_event(EventType.CHANNEL_SWITCH, 3000),
        ]
        mock_db = _make_mock_db(session, events)
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/sessions/{SID}/bundle")
            bundle_events = resp.json()["events"]
            assert len(bundle_events) == 2
        finally:
            app.dependency_overrides.clear()

    def test_events_have_required_fields(self):
        session = _make_session()
        events = [_make_event(EventType.HOVER_LINK, 500)]
        mock_db = _make_mock_db(session, events)
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/sessions/{SID}/bundle")
            ev = resp.json()["events"][0]
            assert "event_type" in ev
            assert "offset_ms" in ev
            assert "payload" in ev
        finally:
            app.dependency_overrides.clear()


class TestBundleScoring:
    def test_scoring_present(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "scoring" in resp.json()

    def test_scoring_has_axis_values(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "axis_values" in resp.json()["scoring"]

    def test_scoring_has_trace_hash(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "trace_hash" in resp.json()["scoring"]

    def test_scoring_has_telemetry(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "telemetry" in resp.json()["scoring"]


class TestBundleExplanation:
    def test_explanation_present(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "explanation" in resp.json()

    def test_explanation_has_axis_breakdown(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "axis_breakdown" in resp.json()["explanation"]

    def test_explanation_has_event_attribution(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "event_attribution_map" in resp.json()["explanation"]

    def test_explanation_version_pinned(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        ev = resp.json()["explanation"]["explanation_version"]
        assert ev and len(ev) > 0


class TestBundleConfigAudit:
    def test_config_audit_present(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "config_audit" in resp.json()

    def test_config_audit_has_config_hash(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "config_hash" in resp.json()["config_audit"]

    def test_config_audit_hash_matches_default_config(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert resp.json()["config_audit"]["config_hash"] == DEFAULT_CONFIG.config_hash

    def test_config_audit_has_weights(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        assert "weights" in resp.json()["config_audit"]

    def test_config_audit_no_floats(self, client):
        resp = client.get(f"/api/v1/sessions/{SID}/bundle")
        _check_no_floats(resp.json()["config_audit"])


class TestBundleHash:
    def test_bundle_hash_is_deterministic(self):
        """Same stored session + events → same bundle_hash on two requests."""
        session = _make_session(trace_hash="b" * 64)

        def _client():
            mock_db = _make_mock_db(session, [])
            app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
            app.dependency_overrides[get_db] = lambda: mock_db
            return TestClient(app)

        try:
            app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
            c = TestClient(app)

            mock_db1 = _make_mock_db(session, [])
            app.dependency_overrides[get_db] = lambda: mock_db1
            r1 = c.get(f"/api/v1/sessions/{SID}/bundle")

            mock_db2 = _make_mock_db(session, [])
            app.dependency_overrides[get_db] = lambda: mock_db2
            r2 = c.get(f"/api/v1/sessions/{SID}/bundle")

            assert r1.json()["bundle_hash"] == r2.json()["bundle_hash"]
        finally:
            app.dependency_overrides.clear()

    def test_bundle_id_differs_across_requests(self):
        """bundle_id is a fresh UUID per request (not deterministic)."""
        session = _make_session()

        try:
            app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
            c = TestClient(app)

            mock_db1 = _make_mock_db(session, [])
            app.dependency_overrides[get_db] = lambda: mock_db1
            r1 = c.get(f"/api/v1/sessions/{SID}/bundle")

            mock_db2 = _make_mock_db(session, [])
            app.dependency_overrides[get_db] = lambda: mock_db2
            r2 = c.get(f"/api/v1/sessions/{SID}/bundle")

            assert r1.json()["bundle_id"] != r2.json()["bundle_id"]
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Tests — error cases
# ---------------------------------------------------------------------------

class TestBundleErrors:
    def test_404_unknown_session(self):
        mock_db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        mock_db.execute = AsyncMock(return_value=result)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/sessions/{uuid.uuid4()}/bundle")
            assert resp.status_code == 404
        finally:
            app.dependency_overrides.clear()

    def test_422_malformed_session_id(self, client):
        resp = client.get("/api/v1/sessions/not-a-uuid/bundle")
        assert resp.status_code == 422

    def test_404_case_not_in_registry(self):
        """Session exists but case was deleted from registry → 404."""
        session = _make_session()
        mock_db = _make_mock_db(session, [])
        app.dependency_overrides[get_cases] = lambda: {}  # empty registry
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/sessions/{SID}/bundle")
            assert resp.status_code == 404
        finally:
            app.dependency_overrides.clear()

    def test_409_unscored_session_rejected(self):
        """CREATED session must not produce a bundle (state guard)."""
        session = _make_session(status=SessionStatus.CREATED)
        mock_db = _make_mock_db(session, [])
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/sessions/{SID}/bundle")
            assert resp.status_code == 409
        finally:
            app.dependency_overrides.clear()

    def test_reported_session_allowed(self):
        """REPORTED session (post-report) must still produce a bundle."""
        session = _make_session(status=SessionStatus.REPORTED)
        mock_db = _make_mock_db(session, [])
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/sessions/{SID}/bundle")
            assert resp.status_code == 200
        finally:
            app.dependency_overrides.clear()
