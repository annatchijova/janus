"""
Tests del webhook de Stripe — foco en correctitud del audit trail e idempotencia.

Regresión del bug: _handle_subscription_deleted registraba siempre
previous_seats=0 porque leía company.seats_purchased DESPUÉS de ponerlo en 0.
"""
from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from backend.app.api.v1 import stripe_webhook as sw


def _mock_db(company):
    db = AsyncMock()
    db.scalar = AsyncMock(return_value=company)
    db.commit = AsyncMock()
    return db


def _capture_audit(monkeypatch):
    """Reemplaza audit() por un capturador de kwargs; devuelve la lista."""
    calls = []

    async def _fake_audit(db, event_type, **kwargs):
        calls.append({"event_type": event_type, **kwargs})

    monkeypatch.setattr(sw, "audit", _fake_audit)
    return calls


class TestSubscriptionDeleted:
    def test_previous_seats_recorded_before_zeroing(self, monkeypatch):
        company = SimpleNamespace(id=uuid.uuid4(), seats_purchased=10)
        db = _mock_db(company)
        calls = _capture_audit(monkeypatch)

        asyncio.run(sw._handle_subscription_deleted(
            {"customer": "cus_123", "id": "sub_1"}, db,
        ))

        # El asiento queda en 0...
        assert company.seats_purchased == 0
        # ...pero el audit registra el valor PREVIO (10), no 0.
        assert len(calls) == 1
        assert calls[0]["meta"]["previous_seats"] == 10
        assert calls[0]["event_type"] == "billing.subscription.deleted"
        db.commit.assert_awaited_once()

    def test_missing_customer_is_noop(self, monkeypatch):
        db = _mock_db(None)
        calls = _capture_audit(monkeypatch)
        asyncio.run(sw._handle_subscription_deleted({"id": "sub_1"}, db))
        assert calls == []
        db.commit.assert_not_awaited()

    def test_unknown_company_skips(self, monkeypatch):
        db = _mock_db(None)  # _find_company_by_customer → None
        calls = _capture_audit(monkeypatch)
        asyncio.run(sw._handle_subscription_deleted(
            {"customer": "cus_x", "id": "sub_1"}, db,
        ))
        assert calls == []
        db.commit.assert_not_awaited()


class TestSubscriptionUpsertIdempotent:
    def test_seats_set_to_absolute_value(self, monkeypatch):
        # El upsert setea el valor ABSOLUTO (no incrementa) → replay idempotente.
        company = SimpleNamespace(id=uuid.uuid4(), seats_purchased=3)
        db = _mock_db(company)
        calls = _capture_audit(monkeypatch)
        sub = {"customer": "cus_1", "id": "sub_1", "status": "active",
               "items": {"data": [{"quantity": 5}, {"quantity": 2}]}}

        asyncio.run(sw._handle_subscription_upsert(sub, db, "customer.subscription.updated"))
        assert company.seats_purchased == 7  # 5+2, absoluto

        # Replay del MISMO evento → mismo estado (idempotente)
        asyncio.run(sw._handle_subscription_upsert(sub, db, "customer.subscription.updated"))
        assert company.seats_purchased == 7
        assert calls[-1]["meta"]["seats_purchased"] == 7

    def test_missing_customer_skips(self, monkeypatch):
        db = _mock_db(None)
        calls = _capture_audit(monkeypatch)
        asyncio.run(sw._handle_subscription_upsert(
            {"id": "sub_1", "items": {"data": []}}, db, "customer.subscription.created",
        ))
        assert calls == []
