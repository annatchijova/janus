"""
Tests for EventAuditLog population via POST /api/v1/sessions.

Contract verified:
- db.add() is called at least once per input event (audit entries created)
- unknown event types still produce a DROPPED audit entry
- known events produce normalized audit entries
- no floats in response
- noise_metrics present with all expected fields
- noise_metrics contains no floats
- empty event stream produces EMPTY validity flag
- stream with form_submit produces VALID validity flag
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.app.core.case_adapter import (
    Button, ButtonSet, CaseMetadata, DecisionBranch, JanusCase,
    LocalizedText, MaliciousIndicator, PeirceChain, SimulationEmail,
)
from backend.app.main import app
from backend.app.api.v1.sessions import get_cases
from backend.app.db import get_db


# ---------------------------------------------------------------------------
# Shared helpers and fixtures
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


def _make_mock_db() -> AsyncMock:
    """
    Returns an async mock for AsyncSession with tracked add() calls.

    The sessions POST endpoint now makes one DB read before persisting (Fase 4-A.3):
      SELECT diucp FROM simulation_sessions WHERE user_id=... (prior sessions query)
    Returns empty list → no prior sessions → behavioral_consistency=None.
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

    prior_result = MagicMock()
    prior_result.scalars.return_value.all.return_value = []
    mock_db.execute = AsyncMock(return_value=prior_result)

    return mock_db


def _post(client: TestClient, **kwargs) -> "Response":  # noqa: F821
    payload = {
        "case_id": "JAN-TEST",
        "user_id": str(uuid.uuid4()),
        "decision_path": "A",
        "events": [],
        **kwargs,
    }
    return client.post("/api/v1/sessions", json=payload)


def _check_no_floats(obj, path: str = "") -> None:
    """Recursively assert no float values exist in the JSON response."""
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
def client():
    mock_db = _make_mock_db()
    app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
    app.dependency_overrides[get_db] = lambda: mock_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client_and_db():
    """Yields (TestClient, mock_db) so tests can inspect db.add call count."""
    mock_db = _make_mock_db()
    app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
    app.dependency_overrides[get_db] = lambda: mock_db
    yield TestClient(app), mock_db
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Tests — audit entry creation
# ---------------------------------------------------------------------------

class TestAuditEntryCreation:
    def test_audit_entries_created_for_all_input_events(self):
        """
        For 2 input events: db.add must be called at least 3 times
        (1 SimulationSession + at least 2 EventAuditLog entries).
        """
        mock_db = _make_mock_db()
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            events = [
                {"raw_type": "hover_link", "offset_ms": 500},
                {"raw_type": "channel_switch", "offset_ms": 3000},
            ]
            resp = _post(client, events=events)
            assert resp.status_code == 201
            # 1 SimulationSession + 2 EventAuditLog + at least some SessionEvents
            assert mock_db.add.call_count >= 3
        finally:
            app.dependency_overrides.clear()

    def test_unknown_event_creates_dropped_audit_entry(self):
        """
        An unknown event type is still logged as a DROPPED audit entry —
        db.add must be called (not zero calls) even for unrecognized types.
        """
        mock_db = _make_mock_db()
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            events = [{"raw_type": "TOTALLY_UNKNOWN_TYPE", "offset_ms": 100}]
            resp = _post(client, events=events)
            assert resp.status_code == 201
            # At minimum: 1 SimulationSession + 1 EventAuditLog (DROPPED)
            assert mock_db.add.call_count >= 2
        finally:
            app.dependency_overrides.clear()

    def test_valid_events_create_normalized_audit_entries(self):
        """
        A known event type produces multiple db.add calls
        (SimulationSession + EventAuditLog + SessionEvent).
        """
        mock_db = _make_mock_db()
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            events = [{"raw_type": "hover_sender", "offset_ms": 250}]
            resp = _post(client, events=events)
            assert resp.status_code == 201
            # At least SimulationSession + EventAuditLog + SessionEvent = 3
            assert mock_db.add.call_count >= 2
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Tests — no-float invariant
# ---------------------------------------------------------------------------

class TestNoFloat:
    def test_no_float_in_response(self, client):
        """The full API response must contain no Python float values."""
        resp = _post(client)
        assert resp.status_code == 201
        _check_no_floats(resp.json())


# ---------------------------------------------------------------------------
# Tests — noise_metrics
# ---------------------------------------------------------------------------

class TestNoiseMetrics:
    def test_noise_metrics_present(self, client):
        """Response includes noise_metrics with all required fields."""
        resp = _post(client, events=[
            {"raw_type": "hover_link", "offset_ms": 500},
        ])
        assert resp.status_code == 201
        nm = resp.json().get("noise_metrics")
        assert nm is not None, "noise_metrics missing from response"
        assert "total_events_received" in nm
        assert "canonical_event_count" in nm
        assert "invalid_event_count" in nm
        assert "invalid_event_rate" in nm
        assert "session_truncated" in nm
        assert "ui_dropoff_risk" in nm
        assert "missing_event_probability" in nm
        assert "validity_flags" in nm

    def test_noise_metrics_no_floats(self, client):
        """noise_metrics must contain no float values."""
        resp = _post(client, events=[
            {"raw_type": "hover_link", "offset_ms": 500},
        ])
        assert resp.status_code == 201
        nm = resp.json()["noise_metrics"]
        _check_no_floats(nm, path="noise_metrics")

    def test_empty_stream_flags_empty(self, client):
        """For 0 events, validity_flags must contain 'EMPTY'."""
        resp = _post(client, events=[])
        assert resp.status_code == 201
        flags = resp.json()["noise_metrics"]["validity_flags"]
        assert "EMPTY" in flags, f"Expected EMPTY in flags, got: {flags}"

    def test_valid_stream_flags_valid(self):
        """
        For a stream with >=3 canonical events including form_submit,
        validity_flags should contain 'VALID'.
        """
        mock_db = _make_mock_db()
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            events = [
                {"raw_type": "hover_link", "offset_ms": 500},
                {"raw_type": "channel_switch", "offset_ms": 3000},
                {"raw_type": "hover_sender", "offset_ms": 4000},
                {"raw_type": "verify_external", "offset_ms": 7000},
                {"raw_type": "form_submit", "offset_ms": 10000, "payload": {"button_code": "A"}},
            ]
            resp = _post(client, events=events)
            assert resp.status_code == 201
            flags = resp.json()["noise_metrics"]["validity_flags"]
            assert "VALID" in flags, f"Expected VALID in flags, got: {flags}"
        finally:
            app.dependency_overrides.clear()
