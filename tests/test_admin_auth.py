"""
Tests for the interim admin guard (require_admin) protecting forensic reads.

Two layers:
- Unit: call require_admin directly with various Authorization headers and
  admin_api_key settings. Direct calls bypass the conftest dependency override.
- Wiring: confirm a protected route actually rejects when the guard is active
  (override removed) and the key is unset (fail-closed).
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock

from backend.app.api.v1.admin_auth import require_admin
from backend.app.config import settings
from backend.app.db import get_db
from backend.app.main import app


class TestRequireAdminUnit:
    def test_403_when_key_not_configured(self, monkeypatch):
        # Fail-closed: empty admin_api_key rejects even a matching empty bearer.
        monkeypatch.setattr(settings, "admin_api_key", "")
        with pytest.raises(HTTPException) as exc:
            require_admin(authorization="Bearer ")
        assert exc.value.status_code == 403

    def test_401_when_header_missing(self, monkeypatch):
        monkeypatch.setattr(settings, "admin_api_key", "s3cret")
        with pytest.raises(HTTPException) as exc:
            require_admin(authorization=None)
        assert exc.value.status_code == 401

    def test_401_when_not_bearer(self, monkeypatch):
        monkeypatch.setattr(settings, "admin_api_key", "s3cret")
        with pytest.raises(HTTPException) as exc:
            require_admin(authorization="Basic s3cret")
        assert exc.value.status_code == 401

    def test_403_when_wrong_key(self, monkeypatch):
        monkeypatch.setattr(settings, "admin_api_key", "s3cret")
        with pytest.raises(HTTPException) as exc:
            require_admin(authorization="Bearer wrong")
        assert exc.value.status_code == 403

    def test_passes_with_correct_key(self, monkeypatch):
        monkeypatch.setattr(settings, "admin_api_key", "s3cret")
        assert require_admin(authorization="Bearer s3cret") is None


class TestRequireAdminWiring:
    def test_protected_endpoint_rejects_when_guard_active(self, monkeypatch):
        # Remove the suite-wide bypass so the real guard runs for this request.
        app.dependency_overrides.pop(require_admin, None)
        monkeypatch.setattr(settings, "admin_api_key", "")  # fail-closed
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        try:
            client = TestClient(app)
            resp = client.get(f"/api/v1/sessions/{uuid.uuid4()}")
            assert resp.status_code == 403
        finally:
            app.dependency_overrides.clear()

    def test_protected_endpoint_accepts_valid_bearer(self, monkeypatch):
        # With the guard active and a correct bearer, auth passes (request then
        # 404s on the mocked-empty DB, proving it got past the guard).
        app.dependency_overrides.pop(require_admin, None)
        monkeypatch.setattr(settings, "admin_api_key", "s3cret")

        mock_db = AsyncMock()
        result = AsyncMock()
        result.scalar_one_or_none = lambda: None
        mock_db.execute = AsyncMock(return_value=result)
        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            client = TestClient(app)
            resp = client.get(
                f"/api/v1/sessions/{uuid.uuid4()}",
                headers={"Authorization": "Bearer s3cret"},
            )
            assert resp.status_code != 403  # passed auth
        finally:
            app.dependency_overrides.clear()
