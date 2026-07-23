"""
Shared pytest fixtures for the Janus test suite.

Forensic/admin endpoints are gated by require_admin (legacy shared-secret) or
require_org_admin (Clerk JWT). The business-logic tests assert behavior, not
authorization, so this autouse fixture neutralizes both guards for every test
that goes through the app. The guards themselves are covered directly in
test_admin_auth.py and test_clerk_auth.py.
"""
import uuid
from unittest.mock import MagicMock

import pytest

from backend.app.main import app
from backend.app.api.v1.admin_auth import require_admin
from backend.app.api.v1.clerk_auth import require_org_admin
from backend.app.models.company import Company

# Fixed company UUID used by the autouse fixture.
# Tests that need a specific company UUID (e.g. IDOR checks) must override
# require_org_admin in their own fixtures.
AUTOUSE_COMPANY_UUID = uuid.UUID("00000000-0000-0000-0000-000000000001")


def _mock_autouse_company() -> Company:
    c = MagicMock(spec=Company)
    c.id = AUTOUSE_COMPANY_UUID
    c.is_active = True  # vestigial — kept for any code still reading it
    c.status = "active"  # the actual gate clerk_auth.py checks now
    return c


@pytest.fixture(autouse=True)
def _bypass_admin_auth():
    app.dependency_overrides[require_admin] = lambda: None
    app.dependency_overrides[require_org_admin] = _mock_autouse_company
    yield
    app.dependency_overrides.pop(require_admin, None)
    app.dependency_overrides.pop(require_org_admin, None)


@pytest.fixture(autouse=True)
def _disable_rate_limit():
    """
    El TestClient comparte IP ("testclient") entre todos los tests, así que
    los límites de producción harían flakear la suite. El limiter en sí se
    cubre en tests dedicados si hace falta — acá se apaga globalmente.
    """
    from backend.app.rate_limit import limiter

    limiter.enabled = False
    yield
    limiter.enabled = True
