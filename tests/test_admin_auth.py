"""
Tests for the legacy admin guard (require_admin).

Unit-level only: call require_admin directly with various Authorization headers
and admin_api_key settings. Direct calls bypass the conftest dependency override.

Note: require_admin no longer protects any API endpoints (all company-scoped
endpoints have been migrated to require_org_admin / Clerk JWT). The unit tests
below verify that the guard function itself behaves correctly — fail-closed when
key is unset, rejects wrong keys, accepts correct bearer.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from backend.app.api.v1.admin_auth import require_admin
from backend.app.config import settings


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


