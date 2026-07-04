"""
Tests de la capa de telemetría (backend/app/telemetry.py).

Contrato:
- sin JANUS_POSTHOG_KEY → no-op total (no se instancia cliente, no hay red)
- con key → capture con distinct_id = "company:<uuid>" (tenant, nunca persona)
- sin company_id → distinct_id = "system"
- fail-open: una excepción del cliente jamás se propaga al request
"""
from __future__ import annotations

import uuid
from unittest.mock import MagicMock

import pytest

from backend.app import telemetry
from backend.app.config import settings


@pytest.fixture(autouse=True)
def _reset():
    telemetry.reset_for_tests()
    yield
    telemetry.reset_for_tests()


def test_sin_key_es_noop(monkeypatch):
    monkeypatch.setattr(settings, "posthog_key", "")
    telemetry.track("session.scored", company_id=uuid.uuid4())
    assert telemetry._get_client() is None


def test_con_key_captura_con_tenant_como_distinct_id(monkeypatch):
    monkeypatch.setattr(settings, "posthog_key", "phk_test")
    fake = MagicMock()
    monkeypatch.setattr(telemetry, "_client", fake)
    monkeypatch.setattr(telemetry, "_client_init_attempted", True)

    cid = uuid.uuid4()
    telemetry.track("assignment.created", company_id=cid, properties={"n_cases": 3})

    fake.capture.assert_called_once()
    kwargs = fake.capture.call_args.kwargs
    assert kwargs["distinct_id"] == f"company:{cid}"
    assert kwargs["event"] == "assignment.created"
    assert kwargs["properties"] == {"n_cases": 3}


def test_sin_company_id_distinct_id_system(monkeypatch):
    fake = MagicMock()
    monkeypatch.setattr(telemetry, "_client", fake)
    monkeypatch.setattr(telemetry, "_client_init_attempted", True)

    telemetry.track("backend.started")
    assert fake.capture.call_args.kwargs["distinct_id"] == "system"


def test_fail_open_excepcion_no_se_propaga(monkeypatch):
    fake = MagicMock()
    fake.capture.side_effect = RuntimeError("posthog caído")
    monkeypatch.setattr(telemetry, "_client", fake)
    monkeypatch.setattr(telemetry, "_client_init_attempted", True)

    # No debe levantar
    telemetry.track("session.scored", company_id=uuid.uuid4())
