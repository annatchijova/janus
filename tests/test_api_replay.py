"""
Tests for POST /api/v1/sessions/{session_id}/replay.

Contract verified:
- 200: valid session produces replay response
- session_id present in response
- hash_verification contains expected_hash, computed_hash, matches
- is_deterministic field present
- trace present with axis_values
- explanation_trace present with axis_breakdown, event_attribution_map, counterfactual_signals
- explanation_version pinned (non-empty)
- no floats in response
- 404: unknown session_id (DB returns None)
- 422: malformed session_id (not a UUID)
- is_deterministic=True when stored hash matches recomputed hash
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.case_adapter import (
    Button, ButtonSet, CaseMetadata, DecisionBranch, JanusCase,
    LocalizedText, MaliciousIndicator, PeirceChain, SimulationEmail,
)
from backend.app.core.context_graph import parse_context_graph
from backend.app.core.decision_trace import DecisionTrace
from backend.app.main import app
from backend.app.api.v1.replay import get_cases
from backend.app.db import get_db
from backend.app.models.session import BehavioralProfile, DecisionPath, EventType, SessionStatus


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
        vectors=[],
        caie_fractures=[],
        mitre_ttps=[],
        carnegie_pattern="",
        cognitive_vulnerability="",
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
SESSION_ID_STR = str(SESSION_UUID)


# ---------------------------------------------------------------------------
# Session mock builder
# ---------------------------------------------------------------------------

def _make_session(trace_hash: str = "a" * 64, config_hash: str | None = None) -> MagicMock:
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
    s.status = SessionStatus.SCORED  # required by state machine guard
    return s


# ---------------------------------------------------------------------------
# DB mock builder
# ---------------------------------------------------------------------------

def _make_mock_db_for_replay(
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
# Test class
# ---------------------------------------------------------------------------

class TestReplay:
    @pytest.fixture(autouse=True)
    def setup(self):
        """Set up a valid default client with a matching session mock."""
        session = _make_session()
        mock_db = _make_mock_db_for_replay(session, [])
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        self.client = TestClient(app)
        yield
        app.dependency_overrides.clear()

    def _post_replay(self, session_id: str = SESSION_ID_STR):
        return self.client.post(f"/api/v1/sessions/{session_id}/replay")

    def test_200_valid_session(self):
        resp = self._post_replay()
        assert resp.status_code == 200

    def test_session_id_in_response(self):
        resp = self._post_replay()
        assert resp.json()["session_id"] == SESSION_ID_STR

    def test_hash_verification_present(self):
        resp = self._post_replay()
        hv = resp.json()["hash_verification"]
        assert "expected_hash" in hv
        assert "computed_hash" in hv
        assert "matches" in hv

    def test_is_deterministic_field_present(self):
        resp = self._post_replay()
        assert "is_deterministic" in resp.json()

    def test_trace_present(self):
        resp = self._post_replay()
        body = resp.json()
        assert "trace" in body
        assert "axis_values" in body["trace"]

    def test_explanation_trace_present(self):
        resp = self._post_replay()
        et = resp.json().get("explanation_trace")
        assert et is not None, "explanation_trace missing from response"
        assert "axis_breakdown" in et
        assert "event_attribution_map" in et
        assert "counterfactual_signals" in et

    def test_explanation_version_pinned(self):
        resp = self._post_replay()
        ev = resp.json()["explanation_trace"]["explanation_version"]
        assert ev and len(ev) > 0, "explanation_version is empty"

    def test_no_floats_in_response(self):
        resp = self._post_replay()
        _check_no_floats(resp.json())

    def test_404_unknown_session(self):
        """When DB returns None for session lookup, endpoint must return 404."""
        mock_db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        mock_db.execute = AsyncMock(return_value=result)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            unknown_id = str(uuid.uuid4())
            resp = client.post(f"/api/v1/sessions/{unknown_id}/replay")
            assert resp.status_code == 404
        finally:
            app.dependency_overrides.clear()

    def test_422_invalid_session_id(self):
        """Non-UUID session_id must produce 422."""
        resp = self.client.post("/api/v1/sessions/not-a-uuid/replay")
        assert resp.status_code == 422

    def test_hash_matches_for_empty_events(self):
        """
        When the stored trace_hash matches the recomputed hash,
        is_deterministic must be True.
        """
        # Compute the expected trace hash using the same inputs
        cg = parse_context_graph(CG_RAW)
        expected_trace = DecisionTrace.build(
            session_id=SESSION_UUID,
            case_id="JAN-TEST",
            case_hash="abc123def456789",
            events=[],
            decision_path="A",
            case_branches=FIXTURE_CASE.to_scoring_branches(),
            context_graph=cg,
            engine_version="1.0.0",
        )
        # Replay increments trace_version by 1, but trace_hash covers the
        # canonical content (case, events, decision), not trace_version itself.
        # We need to match what the replay endpoint actually computes.
        # The replay endpoint calls build() with trace_version=(stored+1) and
        # parent_trace_id=sid, but trace_hash does NOT cover those fields.
        # So the hash computed by the fixture above == hash computed by replay.

        session_with_correct_hash = _make_session(
            trace_hash=expected_trace.trace_hash
        )
        mock_db = _make_mock_db_for_replay(session_with_correct_hash, [])

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(f"/api/v1/sessions/{SESSION_ID_STR}/replay")
            assert resp.status_code == 200
            assert resp.json()["is_deterministic"] is True, (
                f"Expected is_deterministic=True, got {resp.json().get('is_deterministic')}. "
                f"expected_hash={expected_trace.trace_hash}, "
                f"hash_verification={resp.json().get('hash_verification')}"
            )
        finally:
            app.dependency_overrides.clear()
