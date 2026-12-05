"""
Tests for POST /api/v1/sessions

Contract verified:
- 201: valid request produces session with trace_hash
- determinism: identical inputs → identical trace_hash
- 404: unknown case_id
- 422: invalid decision_path
- no floats in response
- behavioral_profile is valid BehavioralProfile value
- risk_tier is valid RiskTier value
- engine_version present
- event normalization: both RawEventType and EventType strings accepted
- empty event stream → valid (minimal session)

Note: prior_consistency is no longer accepted from the client (Fase 4-A.3).
behavioral_consistency is derived from DB history via a prior-sessions query.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app.core.case_adapter import (
    Button, ButtonSet, CaseMetadata, DecisionBranch, JanusCase,
    LocalizedText, MaliciousIndicator, PeirceChain, SimulationEmail,
)
from backend.app.models.session import BehavioralProfile
from backend.app.main import app
from backend.app.api.v1.sessions import get_cases
from backend.app.db import get_db


# ---------------------------------------------------------------------------
# Fixture case (same context_graph as test_api_cases.py)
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
        vectors=["TEST_VECTOR"],
        caie_fractures=[],
        mitre_ttps=["T1566"],
        carnegie_pattern="autoridad",
        cognitive_vulnerability="test",
        neurodivergent_note=_loc(""),
    ),
    peirce_chain=PeirceChain(
        firstness=_loc("firstness"),
        secondness=_loc("secondness"),
        thirdness=_loc("thirdness"),
    ),
    email=SimulationEmail(
        subject=_loc("Urgent"),
        body=_loc("Click here"),
        from_display="Evil Sender",
        from_address=_loc("evil@evil.com"),
        role=_loc("IT"),
    ),
    malicious_indicators=MaliciousIndicator(
        domain_spoofed={"legitimate": "co.com", "spoofed": "c0.com"},
        social_engineering_flags=["urgency"],
    ),
    button_set=ButtonSet(
        primary=[Button(code="A", label=_loc("Click link"))],
        context=[Button(code="CTX_1", label=_loc("Check sender"), reveals=_loc("Not in dir"))],
        decoy=[],
    ),
    decision_tree={
        "A": DecisionBranch(
            key="A", label=_loc("Click"), trigger="A",
            behavioral_profile="COMPROMETIDO", gap=None,
            consequence=_loc("Captured"), forensic_note=_loc("No verify"),
            action_safety=4,
        ),
        "B": DecisionBranch(
            key="B", label=_loc("Report"), trigger="B",
            behavioral_profile="VERIFICA", gap=None,
            consequence=_loc("Safe"), forensic_note=_loc("Verified"),
            action_safety=0,
        ),
        "D": DecisionBranch(
            key="D", label=_loc("Click after checking"), trigger="CTX_1 + A",
            behavioral_profile="VERIFICA", gap=None,
            consequence=_loc("Checked first"), forensic_note=_loc("Verified then acted"),
            action_safety=2,
        ),
        "C": DecisionBranch(
            key="C", label=_loc("Ignore silently"), trigger="C",
            behavioral_profile="CORRECTO_SILENCIOSO", gap="no_report",
            consequence=_loc("No trace"), forensic_note=_loc("Silent"),
            action_safety=1,
        ),
    },
    report_emphasis=_loc("Verify first"),
    context_graph_raw=CG_RAW,
)

FIXTURE_REGISTRY = {"JAN-TEST": FIXTURE_CASE}


# ---------------------------------------------------------------------------
# Async DB mock
# ---------------------------------------------------------------------------

def _make_mock_db():
    """
    Returns an AsyncSession mock for the sessions POST endpoint.

    The endpoint now makes one DB read before persisting (Fase 4-A.3):
      SELECT diucp FROM simulation_sessions WHERE user_id=... (prior sessions)
    All tests start with no prior sessions (empty list).
    """
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.flush = AsyncMock()

    # begin_nested() returns an async context manager (savepoint)
    mock_nested = AsyncMock()
    mock_nested.__aenter__ = AsyncMock(return_value=None)
    mock_nested.__aexit__ = AsyncMock(return_value=False)
    mock_db.begin_nested = MagicMock(return_value=mock_nested)

    # Prior-sessions query returns empty list → no behavioral_consistency
    prior_result = MagicMock()
    prior_result.scalars.return_value.all.return_value = []
    mock_db.execute = AsyncMock(return_value=prior_result)

    return mock_db


# ---------------------------------------------------------------------------
# Test client with dependency overrides
# ---------------------------------------------------------------------------

@pytest.fixture
def client():
    mock_db = _make_mock_db()
    app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
    app.dependency_overrides[get_db] = lambda: mock_db
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _decide(code: str, offset_ms: int = 9000) -> dict:
    """The event that now determines the branch.

    Since 2026-12-05 the server resolves the branch from the ordered history,
    so a test that wants branch X must submit the action X's trigger names.
    Passing decision_path alone no longer selects anything.
    """
    return {
        "raw_type": "form_submit",
        "offset_ms": offset_ms,
        "payload": {"button_code": code},
    }


def _post(client, **kwargs) -> dict:
    payload = {
        "case_id": "JAN-TEST",
        "user_id": str(uuid.uuid4()),
        "decision_path": "A",
        "events": [],
        **kwargs,
    }
    resp = client.post("/api/v1/sessions", json=payload)
    return resp


# ---------------------------------------------------------------------------
# Tests — basic contract
# ---------------------------------------------------------------------------

class TestSessionCreate:
    def test_201_on_valid_request(self, client):
        resp = _post(client)
        assert resp.status_code == 201

    def test_session_id_is_uuid(self, client):
        resp = _post(client)
        sid = resp.json()["session_id"]
        uuid.UUID(sid)   # raises if not valid UUID

    def test_case_id_in_response(self, client):
        resp = _post(client)
        assert resp.json()["case_id"] == "JAN-TEST"

    def test_trace_hash_present(self, client):
        resp = _post(client)
        th = resp.json()["trace_hash"]
        assert isinstance(th, str) and len(th) == 64   # SHA-256 hex

    def test_engine_version_present(self, client):
        resp = _post(client)
        assert "engine_version" in resp.json()

    def test_behavioral_profile_valid(self, client):
        resp = _post(client)
        profile = resp.json()["behavioral_profile"]
        valid_profiles = {p.value for p in BehavioralProfile}
        assert profile in valid_profiles

    def test_risk_tier_valid(self, client):
        resp = _post(client)
        tier = resp.json()["risk_tier"]
        assert tier in {"RESILIENT", "OBSERVANT", "UNCERTAIN", "REQUIRES_TRAINING"}

    def test_diucp_axes_present(self, client):
        resp = _post(client)
        diucp = resp.json()["diucp"]
        assert "verification_depth" in diucp
        assert "action_safety" in diucp
        assert "context_sensitivity" in diucp
        assert "silent_system_failure" in diucp
        assert "diucp" in diucp

    def test_no_floats_in_response(self, client):
        resp = _post(client)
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

    def test_diucp_value_is_string(self, client):
        """Decimal stored as string — never float."""
        resp = _post(client)
        diucp_val = resp.json()["diucp"]["diucp"]
        assert isinstance(diucp_val, str)
        Decimal(diucp_val)   # must be valid Decimal

    def test_context_sensitivity_is_string(self, client):
        resp = _post(client)
        cs = resp.json()["diucp"]["context_sensitivity"]
        assert isinstance(cs, str)
        Decimal(cs)


class TestSessionDeterminism:
    """Same input → same trace_hash (determinism invariant)."""

    def test_trace_hash_stable_across_calls(self, client):
        user_id = str(uuid.uuid4())
        events = [
            {"raw_type": "hover_link", "offset_ms": 1000},
            {"raw_type": "channel_switch", "offset_ms": 5000},
        ]
        resp1 = _post(client, user_id=user_id, decision_path="B", events=events)
        resp2 = _post(client, user_id=user_id, decision_path="B", events=events)
        assert resp1.json()["trace_hash"] == resp2.json()["trace_hash"]

    def test_different_decided_action_different_hash(self, client):
        """The hash follows the action in the history. Previously it followed
        the client's decision_path, which a browser could assert freely."""
        hover = {"raw_type": "hover_link", "offset_ms": 1000}
        resp_a = _post(client, events=[hover, _decide("A")])
        resp_b = _post(client, events=[hover, _decide("B")])
        assert resp_a.json()["trace_hash"] != resp_b.json()["trace_hash"]

    def test_client_decision_path_does_not_change_the_hash(self, client):
        """Two identical histories hash the same however the client labels
        them: the submitted path is recorded, never scored."""
        events = [{"raw_type": "hover_link", "offset_ms": 1000}, _decide("A")]
        resp_a = _post(client, decision_path="A", events=events)
        resp_b = _post(client, decision_path="B", events=events)
        assert resp_a.json()["trace_hash"] == resp_b.json()["trace_hash"]

    def test_different_events_different_hash(self, client):
        resp1 = _post(client, decision_path="A", events=[
            {"raw_type": "hover_link", "offset_ms": 1000}
        ])
        resp2 = _post(client, decision_path="A", events=[
            {"raw_type": "hover_link", "offset_ms": 1000},
            {"raw_type": "channel_switch", "offset_ms": 5000},
        ])
        assert resp1.json()["trace_hash"] != resp2.json()["trace_hash"]


class TestBranchResolvedFromHistory:
    """The defect this endpoint change exists for.

    The browser matched the final button code against branch.trigger, so a
    compound trigger was unreachable and the simple branch absorbed the
    session. Fixture branch D ("CTX_1 + A") and branch A ("A") are the same
    click with and without the context check.
    """

    def _ctx(self, code: str, offset_ms: int = 500) -> dict:
        return {"raw_type": "button_click", "offset_ms": offset_ms,
                "payload": {"button_category": "context", "button_code": code}}

    def test_checking_first_resolves_to_the_compound_branch(self, client):
        resp = _post(client, events=[self._ctx("CTX_1"), _decide("A")])
        assert resp.status_code == 201
        # Used to come back COMPROMETIDO: the careless branch.
        assert resp.json()["behavioral_profile"] == "VERIFICA"
        assert resp.json()["diucp"]["action_safety"] == 2

    def test_not_checking_still_resolves_to_the_simple_branch(self, client):
        resp = _post(client, events=[_decide("A")])
        assert resp.json()["behavioral_profile"] == "COMPROMETIDO"
        assert resp.json()["diucp"]["action_safety"] == 4

    def test_checking_after_deciding_earns_no_credit(self, client):
        resp = _post(client, events=[_decide("A", 100), self._ctx("CTX_1", 900)])
        assert resp.json()["behavioral_profile"] == "COMPROMETIDO"


class TestSessionValidation:
    def test_404_unknown_case(self, client):
        resp = _post(client, case_id="JAN-999")
        assert resp.status_code == 404

    def test_unknown_client_decision_path_is_ignored_not_rejected(self, client):
        """It used to 422. The field is no longer a branch key, so a bogus
        value is recorded and ignored while the events decide the branch."""
        resp = _post(client, decision_path="Z", events=[_decide("A")])
        assert resp.status_code == 201
        assert resp.json()["behavioral_profile"] == "COMPROMETIDO"

    def test_none_decision_path_accepted(self, client):
        """NONE is a valid decision_path."""
        resp = _post(client, decision_path="NONE")
        assert resp.status_code == 201


class TestEventNormalization:
    def test_raw_event_type_accepted(self, client):
        """RawEventType strings from the normalizer vocabulary."""
        events = [
            {"raw_type": "link_hover", "offset_ms": 500},
            {"raw_type": "form_submit", "offset_ms": 10000, "payload": {"button_code": "A"}},
        ]
        resp = _post(client, events=events)
        assert resp.status_code == 201

    def test_canonical_event_type_accepted(self, client):
        """EventType strings passed through directly."""
        events = [
            {"raw_type": "hover_link", "offset_ms": 500},
            {"raw_type": "channel_switch", "offset_ms": 4000},
            {"raw_type": "decision_submit", "offset_ms": 9000},
        ]
        resp = _post(client, decision_path="B", events=events)
        assert resp.status_code == 201

    def test_unknown_event_type_dropped_silently(self, client):
        """Unknown types are silently dropped — not a 422."""
        events = [
            {"raw_type": "TOTALLY_UNKNOWN_EVENT", "offset_ms": 500},
            {"raw_type": "hover_link", "offset_ms": 1000},
        ]
        resp = _post(client, events=events)
        assert resp.status_code == 201

    def test_empty_event_stream_valid(self, client):
        """Empty stream = minimal session (no verification, no action)."""
        resp = _post(client, events=[])
        assert resp.status_code == 201

    def test_verification_events_raise_depth(self, client):
        """Events that should raise verification_depth > 0."""
        events = [
            {"raw_type": "hover_sender", "offset_ms": 500},
            {"raw_type": "channel_switch", "offset_ms": 5000},
        ]
        resp = _post(client, decision_path="B", events=events)
        assert resp.status_code == 201
        depth = resp.json()["diucp"]["verification_depth"]
        assert depth >= 1

    def test_comprometido_branch_high_action_safety(self, client):
        """Branch A has action_safety=4 → case-defined value used."""
        resp = _post(client, events=[_decide("A")])
        assert resp.json()["diucp"]["action_safety"] == 4

    def test_verifica_branch_zero_action_safety(self, client):
        """Branch B has action_safety=0."""
        resp = _post(client, decision_path="B", events=[
            {"raw_type": "channel_switch", "offset_ms": 3000},
        ])
        assert resp.json()["diucp"]["action_safety"] == 0


class TestEventValidation:
    """Strict/soft validation mode and invalid_event_count field."""

    def test_invalid_event_count_zero_on_valid_events(self, client):
        """All events recognized → invalid_event_count = 0."""
        events = [{"raw_type": "hover_link", "offset_ms": 500}]
        resp = _post(client, events=events)
        assert resp.json()["invalid_event_count"] == 0

    def test_invalid_event_count_reflects_dropped_events(self, client):
        """In soft mode, unknown events are dropped and counted."""
        events = [
            {"raw_type": "TOTALLY_UNKNOWN", "offset_ms": 100},
            {"raw_type": "ALSO_UNKNOWN", "offset_ms": 200},
            {"raw_type": "hover_link", "offset_ms": 500},
        ]
        resp = _post(client, events=events)
        assert resp.status_code == 201
        assert resp.json()["invalid_event_count"] == 2

    def test_strict_mode_422_on_unknown_event(self, client):
        """In strict mode, a single unknown event type triggers 422."""
        events = [{"raw_type": "TOTALLY_UNKNOWN", "offset_ms": 100}]
        from backend.app.config import settings
        original = settings.event_validation_mode
        settings.event_validation_mode = "strict"
        try:
            resp = _post(client, events=events)
            assert resp.status_code == 422
        finally:
            settings.event_validation_mode = original

    def test_soft_mode_201_on_unknown_event(self, client):
        """In soft mode (default), unknown events are dropped silently → 201."""
        events = [{"raw_type": "TOTALLY_UNKNOWN", "offset_ms": 100}]
        from backend.app.config import settings
        original = settings.event_validation_mode
        settings.event_validation_mode = "soft"
        try:
            resp = _post(client, events=events)
            assert resp.status_code == 201
        finally:
            settings.event_validation_mode = original


class TestIdempotency:
    """Idempotency-Key header replays original response without re-scoring."""

    def test_idempotency_key_replay(self):
        """Same Idempotency-Key returns the stored session."""
        from decimal import Decimal
        from unittest.mock import AsyncMock, MagicMock
        from sqlalchemy.ext.asyncio import AsyncSession
        from backend.app.models.session import BehavioralProfile, DecisionPath

        # Mock: first execute() returns an existing session (idempotency hit)
        existing = MagicMock()
        existing.id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
        existing.case_id = "JAN-TEST"
        existing.verification_depth = 0
        existing.action_safety = 4
        existing.context_sensitivity = Decimal("0.5000")
        existing.behavioral_consistency = None
        existing.silent_system_failure = False
        existing.diucp = Decimal("0.3000")
        existing.behavioral_profile = BehavioralProfile.COMPROMETIDO
        existing.trace_hash = "a" * 64
        existing.engine_version = "1.0.0"

        mock_db = AsyncMock(spec=AsyncSession)
        existing_result = MagicMock()
        existing_result.scalar_one_or_none.return_value = existing
        mock_db.execute = AsyncMock(return_value=existing_result)

        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.post(
                "/api/v1/sessions",
                json={
                    "case_id": "JAN-TEST",
                    "user_id": str(uuid.uuid4()),
                    "decision_path": "A",
                    "events": [],
                },
                headers={"Idempotency-Key": "test-key-123"},
            )
            assert resp.status_code == 201
            assert resp.json()["session_id"] == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        finally:
            app.dependency_overrides.clear()

    def test_no_idempotency_key_skips_lookup(self, client):
        """Without header, no lookup → normal pipeline."""
        resp = _post(client)
        assert resp.status_code == 201
        assert "session_id" in resp.json()


class TestSessionBehavioralProfile:
    def test_comprometido_branch_a(self, client):
        resp = _post(client, events=[_decide("A")])
        assert resp.json()["behavioral_profile"] == "COMPROMETIDO"

    def test_verifica_branch_b(self, client):
        events = [
            {"raw_type": "channel_switch", "offset_ms": 3000},
            {"raw_type": "verify_external", "offset_ms": 5000},
        ]
        resp = _post(client, events=[*events, _decide("B")])
        assert resp.json()["behavioral_profile"] == "VERIFICA"

    def test_silent_failure_when_no_ticket(self, client):
        """Branch C is CORRECTO_SILENCIOSO with no report → silent_system_failure=True."""
        resp = _post(client, decision_path="C", events=[])
        assert resp.json()["diucp"]["silent_system_failure"] is True
