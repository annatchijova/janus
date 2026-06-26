"""
Tests for GET /health and GET /api/v1/status.

Contract verified:

GET /health (liveness):
- 200 always (no DB dependency)
- engine_version present and matches DIUCP_SPEC_VERSION
- config_hash present and matches DEFAULT_CONFIG.config_hash (64-char hex)
- no floats

GET /api/v1/status (readiness):
- 200 when DB responds
- 503 when DB raises
- engine_version matches DIUCP_SPEC_VERSION
- config_hash matches DEFAULT_CONFIG.config_hash
- db: "ok" when healthy
- db: "error" + db_error key when DB fails
- no floats
"""
from __future__ import annotations

import re
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.main import app
from backend.app.db import get_db
from backend.app.core.diucp_config import DEFAULT_CONFIG
from backend.app.core.schema_version import DIUCP_SPEC_VERSION


HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _check_no_floats(obj, path: str = "") -> None:
    if isinstance(obj, float):
        raise AssertionError(f"Float found at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_no_floats(v, f"{path}[{i}]")


def _make_healthy_db() -> AsyncMock:
    mock_db = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    mock_db.execute = AsyncMock(return_value=result)
    return mock_db


def _make_broken_db() -> AsyncMock:
    mock_db = AsyncMock(spec=AsyncSession)
    mock_db.execute = AsyncMock(side_effect=ConnectionError("DB unreachable"))
    return mock_db


# ---------------------------------------------------------------------------
# GET /health — liveness probe
# ---------------------------------------------------------------------------

class TestHealth:
    @pytest.fixture
    def client(self):
        return TestClient(app)

    def test_200(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200

    def test_engine_version_present(self, client):
        resp = client.get("/health")
        assert "engine_version" in resp.json()

    def test_engine_version_matches_spec(self, client):
        resp = client.get("/health")
        assert resp.json()["engine_version"] == DIUCP_SPEC_VERSION

    def test_config_hash_present(self, client):
        resp = client.get("/health")
        assert "config_hash" in resp.json()

    def test_config_hash_is_hex64(self, client):
        resp = client.get("/health")
        h = resp.json()["config_hash"]
        assert HEX64.match(h), f"config_hash not 64-char hex: {h!r}"

    def test_config_hash_matches_default_config(self, client):
        resp = client.get("/health")
        assert resp.json()["config_hash"] == DEFAULT_CONFIG.config_hash

    def test_no_floats(self, client):
        resp = client.get("/health")
        _check_no_floats(resp.json())

    def test_no_db_dependency(self, client):
        """
        /health must not use the DB — should return 200 even if DB override
        raises, because it doesn't inject the DB dependency.
        """
        broken_db = _make_broken_db()
        app.dependency_overrides[get_db] = lambda: broken_db
        try:
            resp = client.get("/health")
            assert resp.status_code == 200
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/v1/status — readiness probe
# ---------------------------------------------------------------------------

class TestStatus:

    def teardown_method(self, method):
        app.dependency_overrides.clear()

    def _client_healthy(self) -> TestClient:
        app.dependency_overrides[get_db] = lambda: _make_healthy_db()
        return TestClient(app)

    def _client_broken(self) -> TestClient:
        app.dependency_overrides[get_db] = lambda: _make_broken_db()
        return TestClient(app)

    def test_200_when_db_healthy(self):
        resp = self._client_healthy().get("/api/v1/status")
        assert resp.status_code == 200

    def test_503_when_db_broken(self):
        resp = self._client_broken().get("/api/v1/status")
        assert resp.status_code == 503

    def test_engine_version_present(self):
        resp = self._client_healthy().get("/api/v1/status")
        assert "engine_version" in resp.json()

    def test_engine_version_matches_spec(self):
        resp = self._client_healthy().get("/api/v1/status")
        assert resp.json()["engine_version"] == DIUCP_SPEC_VERSION

    def test_config_hash_present(self):
        resp = self._client_healthy().get("/api/v1/status")
        assert "config_hash" in resp.json()

    def test_config_hash_is_hex64(self):
        resp = self._client_healthy().get("/api/v1/status")
        h = resp.json()["config_hash"]
        assert HEX64.match(h), f"config_hash not 64-char hex: {h!r}"

    def test_config_hash_matches_default_config(self):
        resp = self._client_healthy().get("/api/v1/status")
        assert resp.json()["config_hash"] == DEFAULT_CONFIG.config_hash

    def test_db_ok_when_healthy(self):
        resp = self._client_healthy().get("/api/v1/status")
        assert resp.json()["db"] == "ok"

    def test_db_error_when_broken(self):
        resp = self._client_broken().get("/api/v1/status")
        assert resp.json()["db"] == "error"

    def test_db_error_key_present_when_broken(self):
        """db_error key provides the exception class name."""
        resp = self._client_broken().get("/api/v1/status")
        assert "db_error" in resp.json()
        assert isinstance(resp.json()["db_error"], str)

    def test_db_error_key_absent_when_healthy(self):
        """db_error key must not appear when DB is healthy."""
        resp = self._client_healthy().get("/api/v1/status")
        assert "db_error" not in resp.json()

    def test_no_floats_healthy(self):
        resp = self._client_healthy().get("/api/v1/status")
        _check_no_floats(resp.json())

    def test_no_floats_broken(self):
        resp = self._client_broken().get("/api/v1/status")
        _check_no_floats(resp.json())
