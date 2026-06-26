"""
Shared pytest fixtures for the Janus test suite.

Forensic/admin read endpoints are gated by require_admin (interim shared-secret
guard, see backend/app/api/v1/admin_auth.py). The business-logic tests assert
behavior, not authorization, so this autouse fixture neutralizes the guard for
every test that goes through the app. The guard itself is covered directly in
test_admin_auth.py.
"""
import pytest

from backend.app.main import app
from backend.app.api.v1.admin_auth import require_admin


@pytest.fixture(autouse=True)
def _bypass_admin_auth():
    app.dependency_overrides[require_admin] = lambda: None
    yield
    app.dependency_overrides.pop(require_admin, None)
