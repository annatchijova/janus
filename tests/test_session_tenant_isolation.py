"""
Regresión de aislamiento multi-tenant (Hallazgo 1 de la revisión de seguridad):
los flujos de creación de SimulationSession no seteaban company_id, y seis
endpoints de admin filtran por esa columna. Con company_id NULL, el aislamiento
era ilusorio (fail-closed) y funcionalmente roto.

Estos tests capturan el SimulationSession construido y afirman que company_id se
propaga desde el tenant real (user.company_id en el flujo user).
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db import get_db
from backend.app.api.v1.sessions import get_cases
from backend.app.models.session import SimulationSession

# Reutiliza el registro de casos de fixture del test principal.
from tests.test_api_sessions import FIXTURE_REGISTRY


COMPANY_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


def _query_aware_db(user_company_id):
    """
    Mock de AsyncSession donde la query de existencia de usuario devuelve un
    row (id, company_id) y la de sesiones previas devuelve vacío.
    """
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.flush = AsyncMock()

    nested = AsyncMock()
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=False)
    db.begin_nested = MagicMock(return_value=nested)

    async def _execute(stmt, *a, **k):
        text = str(stmt).lower()
        result = MagicMock()
        if "users" in text:
            # SELECT users.id, users.company_id ...
            result.first.return_value = SimpleNamespace(
                id=USER_ID, company_id=user_company_id
            )
        else:
            # Prior-consistency y cualquier otra: vacío.
            result.scalars.return_value.all.return_value = []
            result.first.return_value = None
            result.scalar_one_or_none.return_value = None
        return result

    db.execute = AsyncMock(side_effect=_execute)
    return db


def _added_session(db) -> SimulationSession | None:
    for call in db.add.call_args_list:
        obj = call.args[0]
        if isinstance(obj, SimulationSession):
            return obj
    return None


@pytest.fixture
def _client_factory():
    created = {}

    def make(user_company_id):
        db = _query_aware_db(user_company_id)
        created["db"] = db
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: db
        return TestClient(app)

    yield make, created
    app.dependency_overrides.clear()


class TestUserFlowCompanyId:
    def test_company_id_propagated_from_user(self, _client_factory):
        make, created = _client_factory
        client = make(COMPANY_ID)
        resp = client.post("/api/v1/sessions", json={
            "case_id": "JAN-TEST", "user_id": str(USER_ID),
            "decision_path": "A", "events": [],
        })
        assert resp.status_code == 201, resp.text
        session = _added_session(created["db"])
        assert session is not None
        assert session.company_id == COMPANY_ID
        assert session.user_id == USER_ID

    def test_anonymous_session_has_null_company_id(self, _client_factory):
        # user_id no registrado (la query de usuario no matchea) → anónima.
        make, created = _client_factory
        db = AsyncMock()
        db.add = MagicMock(); db.commit = AsyncMock(); db.flush = AsyncMock()
        nested = AsyncMock()
        nested.__aenter__ = AsyncMock(return_value=None)
        nested.__aexit__ = AsyncMock(return_value=False)
        db.begin_nested = MagicMock(return_value=nested)
        empty = MagicMock()
        empty.first.return_value = None
        empty.scalars.return_value.all.return_value = []
        empty.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=empty)
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: db

        resp = client = TestClient(app).post("/api/v1/sessions", json={
            "case_id": "JAN-TEST", "user_id": str(uuid.uuid4()),
            "decision_path": "A", "events": [],
        })
        assert resp.status_code == 201, resp.text
        session = _added_session(db)
        assert session is not None
        assert session.company_id is None      # anónima → sin tenant
        assert session.user_id is None
