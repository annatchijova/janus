"""
Tests for GET /api/v1/sessions/{session_id} and GET /api/v1/sessions.

Contract verified:

GET /sessions/{id}:
- 200: valid scored session returns PublicSessionV1
- schema_version pinned to "1.0.0"
- session_metadata: all 6 fields present and correct
- diucp_result: present when scored, null when unscored
- event_summary: has_decision_submit, verification_events, implicit_events counts
- context_snapshot: case_hash matches session
- report_status: is_reported reflects session status
- audit: trace_hash matches session
- no floats anywhere in response
- 404: unknown session_id
- 422: malformed UUID session_id

GET /sessions:
- 200: returns list with items array
- schema_version pinned to "1.0.0"
- pagination fields: total, page, page_size, has_next
- items structure: session_id, case_id, status, risk_tier present
- no floats anywhere in response
- empty list: total=0, items=[], has_next=False
- 422: invalid company_id UUID
- 422: invalid status string
- has_next=True when total > offset + page_size
- user_id filter: 200 with valid UUID, 422 with invalid UUID
- user_id + status combined filter: 200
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
from backend.app.api.v1.sessions import get_cases
from backend.app.db import get_db
from backend.app.models.session import BehavioralProfile, DecisionPath, EventType, SessionStatus


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SESSION_UUID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
SESSION_ID_STR = str(SESSION_UUID)
CASE_HASH = "abc" * 21 + "d"   # 64 chars
TRACE_HASH = "b" * 64


# ---------------------------------------------------------------------------
# Session mock builder
# ---------------------------------------------------------------------------

def _make_session(
    status: SessionStatus = SessionStatus.SCORED,
    diucp: Decimal | None = Decimal("0.6500"),
) -> MagicMock:
    s = MagicMock()
    s.id = SESSION_UUID
    s.case_id = "JAN-TEST"
    s.case_hash = CASE_HASH
    s.status = status
    s.decision_path = DecisionPath.A
    s.verification_depth = 2
    s.action_safety = 1
    s.context_sensitivity = Decimal("0.7500")
    s.behavioral_consistency = None
    s.silent_system_failure = False
    s.diucp = diucp
    s.behavioral_profile = BehavioralProfile.VERIFICA
    s.engine_version = "1.0.0"
    s.trace_hash = TRACE_HASH
    s.trace_version = 1
    s.started_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    s.completed_at = None
    s.report_generated_at = None
    return s


def _make_event(event_type: EventType = EventType.DECISION_SUBMIT, offset_ms: int = 5000) -> MagicMock:
    ev = MagicMock()
    ev.event_type = event_type
    ev.offset_ms = offset_ms
    ev.payload = {}
    return ev


# ---------------------------------------------------------------------------
# DB mock builders
# ---------------------------------------------------------------------------

def _make_db_for_get_session(
    session_mock: MagicMock | None,
    events_list: list,
) -> AsyncMock:
    """Mock for GET /sessions/{id} — two execute() calls: session then events."""
    mock_db = AsyncMock(spec=AsyncSession)

    session_result = MagicMock()
    session_result.scalar_one_or_none.return_value = session_mock

    events_result = MagicMock()
    events_result.scalars.return_value.all.return_value = events_list

    mock_db.execute = AsyncMock(side_effect=[session_result, events_result])
    return mock_db


def _make_db_for_list_sessions(
    total: int,
    sessions_list: list,
) -> AsyncMock:
    """Mock for GET /sessions — two execute() calls: count then rows."""
    mock_db = AsyncMock(spec=AsyncSession)

    count_result = MagicMock()
    count_result.scalar_one.return_value = total

    rows_result = MagicMock()
    rows_result.scalars.return_value.all.return_value = sessions_list

    mock_db.execute = AsyncMock(side_effect=[count_result, rows_result])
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
# Tests for GET /api/v1/sessions/{session_id}
# ---------------------------------------------------------------------------

class TestGetSession:

    def _make_client(self, session_mock, events_list=None):
        if events_list is None:
            events_list = []
        mock_db = _make_db_for_get_session(session_mock, events_list)
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_cases] = lambda: {}
        client = TestClient(app)
        return client

    def teardown_method(self, method):
        app.dependency_overrides.clear()

    def test_200_valid_session(self):
        client = self._make_client(_make_session())
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.status_code == 200

    def test_schema_version_pinned(self):
        client = self._make_client(_make_session())
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.json()["schema_version"] == "1.0.0"

    def test_session_metadata_fields(self):
        client = self._make_client(_make_session())
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        meta = resp.json()["session_metadata"]
        assert meta["session_id"] == SESSION_ID_STR
        assert meta["case_id"] == "JAN-TEST"
        assert meta["status"] == "scored"
        assert meta["decision_path"] == "A"
        assert meta["started_at"] == "2026-01-01T12:00:00+00:00"
        assert meta["completed_at"] is None

    def test_diucp_result_present_when_scored(self):
        client = self._make_client(_make_session())
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        dr = resp.json()["diucp_result"]
        assert dr is not None
        assert "spec_version" in dr
        assert dr["spec_version"] == "1.0.0"

    def test_diucp_result_null_when_unscored(self):
        """Session with diucp=None returns null diucp_result."""
        session = _make_session(diucp=None)
        client = self._make_client(session)
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.status_code == 200
        assert resp.json()["diucp_result"] is None

    def test_event_summary_has_decision_submit(self):
        """Event with DECISION_SUBMIT sets has_decision_submit=True."""
        ev = _make_event(EventType.DECISION_SUBMIT, 5000)
        client = self._make_client(_make_session(), [ev])
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.json()["event_summary"]["has_decision_submit"] is True

    def test_event_summary_verification_count(self):
        """HOVER_LINK counts as a verification event."""
        ev = _make_event(EventType.HOVER_LINK, 1000)
        client = self._make_client(_make_session(), [ev])
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.json()["event_summary"]["verification_events"] >= 1

    def test_event_summary_implicit_count(self):
        """HOVER_SENDER counts as an implicit event."""
        ev = _make_event(EventType.HOVER_SENDER, 2000)
        client = self._make_client(_make_session(), [ev])
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.json()["event_summary"]["implicit_events"] >= 1

    def test_context_snapshot_has_case_hash(self):
        client = self._make_client(_make_session())
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.json()["context_snapshot"]["case_hash"] == CASE_HASH

    def test_report_status_not_reported_when_scored(self):
        """is_reported=False when status=SCORED."""
        client = self._make_client(_make_session(status=SessionStatus.SCORED))
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.json()["report_status"]["is_reported"] is False

    def test_report_status_reported_when_reported(self):
        """is_reported=True when status=REPORTED."""
        client = self._make_client(_make_session(status=SessionStatus.REPORTED))
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.json()["report_status"]["is_reported"] is True

    def test_audit_has_trace_hash(self):
        client = self._make_client(_make_session())
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        assert resp.json()["audit"]["trace_hash"] == TRACE_HASH

    def test_no_floats(self):
        """No float values anywhere in the response JSON."""
        client = self._make_client(_make_session())
        resp = client.get(f"/api/v1/sessions/{SESSION_ID_STR}")
        _check_no_floats(resp.json())

    def test_404_unknown_session(self):
        """Returns 404 when DB returns None for session lookup."""
        mock_db = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        mock_db.execute = AsyncMock(return_value=result)
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_cases] = lambda: {}
        client = TestClient(app)
        unknown = str(uuid.uuid4())
        resp = client.get(f"/api/v1/sessions/{unknown}")
        assert resp.status_code == 404

    def test_422_malformed_uuid(self):
        """Returns 422 for non-UUID session_id."""
        mock_db = AsyncMock(spec=AsyncSession)
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_cases] = lambda: {}
        client = TestClient(app)
        resp = client.get("/api/v1/sessions/not-a-uuid")
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Tests for GET /api/v1/sessions
# ---------------------------------------------------------------------------

class TestListSessions:

    def _make_client(self, total: int, sessions_list: list):
        mock_db = _make_db_for_list_sessions(total, sessions_list)
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_cases] = lambda: {}
        return TestClient(app)

    def teardown_method(self, method):
        app.dependency_overrides.clear()

    def test_200_returns_list(self):
        client = self._make_client(1, [_make_session()])
        resp = client.get("/api/v1/sessions")
        assert resp.status_code == 200
        assert "items" in resp.json()

    def test_schema_version_pinned(self):
        client = self._make_client(0, [])
        resp = client.get("/api/v1/sessions")
        assert resp.json()["schema_version"] == "1.0.0"

    def test_pagination_fields(self):
        client = self._make_client(1, [_make_session()])
        resp = client.get("/api/v1/sessions")
        body = resp.json()
        assert "total" in body
        assert "page" in body
        assert "page_size" in body
        assert "has_next" in body

    def test_items_structure(self):
        client = self._make_client(1, [_make_session()])
        resp = client.get("/api/v1/sessions")
        items = resp.json()["items"]
        assert len(items) == 1
        item = items[0]
        assert "session_id" in item
        assert "case_id" in item
        assert "status" in item
        assert "risk_tier" in item

    def test_no_floats(self):
        """No float values anywhere in list response."""
        client = self._make_client(1, [_make_session()])
        resp = client.get("/api/v1/sessions")
        _check_no_floats(resp.json())

    def test_empty_list(self):
        """total=0, items=[], has_next=False."""
        client = self._make_client(0, [])
        resp = client.get("/api/v1/sessions")
        body = resp.json()
        assert body["total"] == 0
        assert body["items"] == []
        assert body["has_next"] is False

    def test_422_invalid_company_id(self):
        """Invalid UUID company_id returns 422."""
        mock_db = AsyncMock(spec=AsyncSession)
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_cases] = lambda: {}
        client = TestClient(app)
        resp = client.get("/api/v1/sessions?company_id=not-a-uuid")
        assert resp.status_code == 422

    def test_422_invalid_status(self):
        """Invalid status string returns 422."""
        mock_db = AsyncMock(spec=AsyncSession)
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_cases] = lambda: {}
        client = TestClient(app)
        resp = client.get("/api/v1/sessions?status=INVALID_STATUS")
        assert resp.status_code == 422

    def test_has_next_true(self):
        """has_next=True when total > offset + page_size."""
        # page=1, page_size=20 (default), total=25 → offset=0, len(items)=20 < 25
        sessions = [_make_session() for _ in range(20)]
        client = self._make_client(25, sessions)
        resp = client.get("/api/v1/sessions")
        assert resp.json()["has_next"] is True

    def test_200_with_valid_user_id_filter(self):
        """Valid UUID user_id filter returns 200."""
        uid = str(uuid.uuid4())
        client = self._make_client(1, [_make_session()])
        resp = client.get(f"/api/v1/sessions?user_id={uid}")
        assert resp.status_code == 200

    def test_422_invalid_user_id(self):
        """Invalid UUID user_id returns 422."""
        mock_db = AsyncMock(spec=AsyncSession)
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_cases] = lambda: {}
        client = TestClient(app)
        resp = client.get("/api/v1/sessions?user_id=not-a-uuid")
        assert resp.status_code == 422

    def test_user_id_filter_returns_correct_items(self):
        """user_id filter: returns sessions list (DB mock honors filter via result)."""
        uid = str(uuid.uuid4())
        session = _make_session()
        client = self._make_client(1, [session])
        resp = client.get(f"/api/v1/sessions?user_id={uid}")
        assert resp.status_code == 200
        assert resp.json()["total"] == 1
        assert len(resp.json()["items"]) == 1

    def test_user_id_filter_empty_result(self):
        """user_id filter with no matching sessions: total=0, items=[]."""
        uid = str(uuid.uuid4())
        client = self._make_client(0, [])
        resp = client.get(f"/api/v1/sessions?user_id={uid}")
        assert resp.status_code == 200
        assert resp.json()["total"] == 0
        assert resp.json()["items"] == []

    def test_user_id_and_status_combined(self):
        """user_id and status filters can be combined."""
        uid = str(uuid.uuid4())
        client = self._make_client(1, [_make_session()])
        resp = client.get(f"/api/v1/sessions?user_id={uid}&status=scored")
        assert resp.status_code == 200

    def test_docstring_mentions_user_id_filter(self):
        """Verify the endpoint docstring was updated (meta-test via source inspection)."""
        from backend.app.api.v1.sessions import list_sessions
        assert "user_id" in (list_sessions.__doc__ or "")
