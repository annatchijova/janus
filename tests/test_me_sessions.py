"""
Tests de POST /api/v1/me/sessions — historial personal autenticado (P1).

Contrato verificado:
- la identidad sale del JWT (require_clerk_user), NUNCA del body
- user_id del body (si alguien lo manda) se ignora por completo
- token_id=None, company_id=user.company_id (CHECK token_xor_user respetado)
- sin auth → 401 (fail-closed)
- caso inexistente → 404; decision_path inválido → 422
- Idempotency-Key ajeno (otro user_id) NO replica la sesión de otro usuario
- sin historial previo → behavioral_consistency None; respuesta sin floats
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.app.api.v1.clerk_auth import require_clerk_user
from backend.app.api.v1.me_sessions import get_cases
from backend.app.db import get_db
from backend.app.main import app
from tests.test_api_sessions import FIXTURE_REGISTRY

USER_ID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
COMPANY_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")

MOCK_USER = SimpleNamespace(id=USER_ID, company_id=COMPANY_ID, is_active=True)


def _make_mock_db(execute_results: list | None = None):
    """DB mock. execute_results: secuencia de resultados para db.execute
    (idempotencia → prior consistency → ...). Default: vacío en todo."""
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.flush = AsyncMock()

    nested = AsyncMock()
    nested.__aenter__ = AsyncMock(return_value=None)
    nested.__aexit__ = AsyncMock(return_value=False)
    mock_db.begin_nested = MagicMock(return_value=nested)

    empty = MagicMock()
    empty.scalars.return_value.all.return_value = []
    empty.scalar_one_or_none.return_value = None
    if execute_results is None:
        mock_db.execute = AsyncMock(return_value=empty)
    else:
        mock_db.execute = AsyncMock(side_effect=execute_results + [empty] * 10)
    return mock_db


@pytest.fixture
def client():
    mock_db = _make_mock_db()
    app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[require_clerk_user] = lambda: MOCK_USER
    yield TestClient(app), mock_db
    app.dependency_overrides.clear()


def _payload(**overrides) -> dict:
    p = {
        "case_id": "JAN-TEST",
        "decision_path": "B",
        "events": [
            {"raw_type": "sender_hover", "offset_ms": 500, "payload": {}},
            {"raw_type": "form_submit", "offset_ms": 9000, "payload": {}},
        ],
    }
    p.update(overrides)
    return p


def _added_session(mock_db):
    """Primer objeto agregado con db.add — el SimulationSession."""
    from backend.app.models.session import SimulationSession
    for call in mock_db.add.call_args_list:
        obj = call.args[0]
        if isinstance(obj, SimulationSession):
            return obj
    raise AssertionError("No se persistió ningún SimulationSession")


class TestIdentityFromJwt:
    def test_201_session_linked_to_jwt_user(self, client):
        c, mock_db = client
        r = c.post("/api/v1/me/sessions", json=_payload())
        assert r.status_code == 201, r.text
        s = _added_session(mock_db)
        assert s.user_id == USER_ID
        assert s.company_id == COMPANY_ID
        assert s.token_id is None

    def test_user_id_in_body_is_ignored(self, client):
        """Mandar user_id en el body no cambia la identidad (clase de bug H2)."""
        c, mock_db = client
        victim = str(uuid.uuid4())
        r = c.post("/api/v1/me/sessions", json=_payload(user_id=victim))
        assert r.status_code == 201
        s = _added_session(mock_db)
        assert s.user_id == USER_ID          # identidad del JWT
        assert str(s.user_id) != victim      # jamás la del body

    def test_sin_auth_401(self):
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: _make_mock_db()
        try:
            c = TestClient(app)
            r = c.post("/api/v1/me/sessions", json=_payload())
            assert r.status_code == 401
        finally:
            app.dependency_overrides.clear()


class TestValidation:
    def test_caso_inexistente_404(self, client):
        c, _ = client
        r = c.post("/api/v1/me/sessions", json=_payload(case_id="NO-EXISTE"))
        assert r.status_code == 404

    def test_decision_path_invalido_422(self, client):
        c, _ = client
        r = c.post("/api/v1/me/sessions", json=_payload(decision_path="Z"))
        assert r.status_code == 422


class TestResponseContract:
    def test_sin_historial_consistency_none_y_sin_floats(self, client):
        c, _ = client
        body = c.post("/api/v1/me/sessions", json=_payload()).json()
        assert body["diucp"]["behavioral_consistency"] is None
        # Todo Decimal viaja como string
        assert isinstance(body["diucp"]["diucp"], str)
        assert isinstance(body["diucp"]["context_sensitivity"], str)
        assert isinstance(body["noise_metrics"]["invalid_event_rate"], str)
        assert body["trace_hash"] and len(body["trace_hash"]) == 64


class TestIdempotencyBinding:
    def test_key_de_otro_usuario_no_replica(self):
        """Un Idempotency-Key cuya sesión pertenece a OTRO usuario no debe
        devolver esa sesión — se procesa fresco (binding user_id + case_id)."""
        from backend.app.models.session import SimulationSession

        other_session = MagicMock(spec=SimulationSession)
        other_session.id = uuid.uuid4()
        other_session.case_id = "JAN-TEST"
        other_session.user_id = uuid.uuid4()   # OTRO usuario

        idem_result = MagicMock()
        idem_result.scalar_one_or_none.return_value = other_session

        mock_db = _make_mock_db(execute_results=[idem_result])
        app.dependency_overrides[get_cases] = lambda: FIXTURE_REGISTRY
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[require_clerk_user] = lambda: MOCK_USER
        try:
            c = TestClient(app)
            r = c.post(
                "/api/v1/me/sessions", json=_payload(),
                headers={"Idempotency-Key": "clave-ajena"},
            )
            assert r.status_code == 201
            # No replicó la sesión ajena: se creó una nueva
            assert r.json()["session_id"] != str(other_session.id)
            s = _added_session(mock_db)
            assert s.user_id == USER_ID
        finally:
            app.dependency_overrides.clear()
