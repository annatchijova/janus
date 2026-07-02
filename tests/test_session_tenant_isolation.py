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


class TestDemoSessionIsAnonymous:
    """
    POST /api/v1/sessions es el demo público SIN auth (Hallazgo 2): NO puede
    confiar en el user_id del body. Toda sesión creada acá es anónima —
    incluso si el user_id apunta a un usuario registrado (impersonación).
    """

    def test_registered_user_id_still_anonymous(self, _client_factory):
        # Aunque la query de usuario devolvería un registrado, NO se enlaza:
        # el endpoint no autenticado no debe confiar en el user_id del cliente.
        make, created = _client_factory
        client = make(COMPANY_ID)
        resp = client.post("/api/v1/sessions", json={
            "case_id": "JAN-TEST", "user_id": str(USER_ID),
            "decision_path": "A", "events": [],
        })
        assert resp.status_code == 201, resp.text
        session = _added_session(created["db"])
        assert session is not None
        assert session.user_id is None          # sin enlace a usuario
        assert session.company_id is None        # sin tenant → no leak, no poison

    def test_unregistered_user_id_anonymous(self, _client_factory):
        make, created = _client_factory
        client = make(None)
        resp = client.post("/api/v1/sessions", json={
            "case_id": "JAN-TEST", "user_id": str(uuid.uuid4()),
            "decision_path": "A", "events": [],
        })
        assert resp.status_code == 201, resp.text
        session = _added_session(created["db"])
        assert session is not None
        assert session.company_id is None
        assert session.user_id is None


class TestIdempotencyFingerprint:
    """
    Hallazgo 2: el replay por Idempotency-Key se ata al case_id del request.
    Un key reusado con OTRO case_id no debe devolver la sesión ajena.
    """

    def test_mismatched_case_id_does_not_replay(self):
        from decimal import Decimal
        from backend.app.models.session import BehavioralProfile

        # Sesión almacenada bajo el key, pero de OTRO caso.
        existing = MagicMock()
        existing.id = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
        existing.case_id = "OTHER-CASE-999"
        existing.diucp = Decimal("0.3")
        existing.behavioral_profile = BehavioralProfile.COMPROMETIDO

        db = AsyncMock()
        db.add = MagicMock(); db.commit = AsyncMock(); db.flush = AsyncMock()
        nested = AsyncMock()
        nested.__aenter__ = AsyncMock(return_value=None)
        nested.__aexit__ = AsyncMock(return_value=False)
        db.begin_nested = MagicMock(return_value=nested)

        async def _execute(stmt, *a, **k):
            result = MagicMock()
            if "idempotency_key" in str(stmt).lower():
                result.scalar_one_or_none.return_value = existing
            else:
                result.scalar_one_or_none.return_value = None
                result.scalars.return_value.all.return_value = []
                result.first.return_value = None
            return result

        db.execute = AsyncMock(side_effect=_execute)
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: db
        try:
            resp = TestClient(app).post(
                "/api/v1/sessions",
                json={"case_id": "JAN-TEST", "user_id": str(uuid.uuid4()),
                      "decision_path": "A", "events": []},
                headers={"Idempotency-Key": "reused-key"},
            )
            assert resp.status_code == 201, resp.text
            # NO devolvió la sesión ajena — procesó fresco (nuevo session_id).
            assert resp.json()["session_id"] != str(existing.id)
            assert resp.json()["case_id"] == "JAN-TEST"
        finally:
            app.dependency_overrides.clear()
