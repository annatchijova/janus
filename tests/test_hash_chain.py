"""
Tests del hash chain (core/hash_chain.py + core/audit.py + endpoint integrity).

Contrato verificado:
- cadena válida verifica ok (audit_events y event_audit_logs)
- tampering de contenido → detectado con el seq exacto
- linkage roto (prev_hash alterado) → detectado
- eslabón borrado / insertado → discontinuidad de seq detectada
- audit() encadena: genesis en el primer evento, prev_hash correcto después
- endpoint /audit/integrity: 200 válido, detecta cadena manipulada
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.app.core.audit import (
    audit,
    chain_event_audit_hashes,
    chain_key_for,
    verify_audit_chain,
    verify_event_audit_chain,
)
from backend.app.core.hash_chain import (
    GENESIS_HASH,
    ChainLink,
    compute_entry_hash,
    verify_chain,
)
from backend.app.db import get_db
from backend.app.main import app
from tests.conftest import AUTOUSE_COMPANY_UUID


# ---------------------------------------------------------------------------
# Cadena genérica (pura)
# ---------------------------------------------------------------------------

def _build_links(n: int) -> list[ChainLink]:
    links = []
    prev = GENESIS_HASH
    for seq in range(1, n + 1):
        payload = {"data": f"evento-{seq}"}
        eh = compute_entry_hash(seq, prev, payload)
        links.append(ChainLink(seq=seq, prev_hash=prev, entry_hash=eh, payload=payload))
        prev = eh
    return links


class TestVerifyChain:
    def test_valid_chain(self):
        r = verify_chain(_build_links(5))
        assert r.valid and r.length == 5

    def test_empty_chain_is_valid(self):
        assert verify_chain([]).valid

    def test_tampered_content_detected(self):
        links = _build_links(5)
        links[2] = ChainLink(
            seq=links[2].seq, prev_hash=links[2].prev_hash,
            entry_hash=links[2].entry_hash,
            payload={"data": "evento-3-ALTERADO"},
        )
        r = verify_chain(links)
        assert not r.valid
        assert r.first_invalid_seq == 3
        assert "tampered_content" in r.reason

    def test_deleted_link_detected(self):
        links = _build_links(5)
        del links[2]  # borra seq=3
        r = verify_chain(links)
        assert not r.valid
        assert r.first_invalid_seq == 4
        assert "seq_discontinuity" in r.reason

    def test_broken_linkage_detected(self):
        links = _build_links(3)
        # Reemplaza el eslabón 2 con un prev_hash falso pero entry_hash recomputado
        fake_prev = "f" * 64
        payload = links[1].payload
        links[1] = ChainLink(
            seq=2, prev_hash=fake_prev,
            entry_hash=compute_entry_hash(2, fake_prev, payload),
            payload=payload,
        )
        r = verify_chain(links)
        assert not r.valid
        assert r.first_invalid_seq == 2
        assert "broken_linkage" in r.reason


# ---------------------------------------------------------------------------
# audit() — append encadenado
# ---------------------------------------------------------------------------

def _mock_db(last_row=None):
    db = AsyncMock()
    db.add = MagicMock()
    db.get_bind = MagicMock(return_value=SimpleNamespace(dialect=SimpleNamespace(name="sqlite")))
    result = MagicMock()
    result.first.return_value = last_row
    db.execute = AsyncMock(return_value=result)
    return db


class TestAuditAppend:
    def test_first_event_anchors_at_genesis(self):
        db = _mock_db(last_row=None)
        event = asyncio.run(audit(
            db, "assignment.created", actor_type="org_admin",
            company_id=AUTOUSE_COMPANY_UUID, meta={"name": "Q3"},
        ))
        assert event.seq == 1
        assert event.prev_hash == GENESIS_HASH
        assert event.chain_key == str(AUTOUSE_COMPANY_UUID)
        assert len(event.entry_hash) == 64
        db.add.assert_called_once()

    def test_second_event_links_to_first(self):
        db1 = _mock_db(last_row=None)
        e1 = asyncio.run(audit(
            db1, "assignment.created", actor_type="org_admin",
            company_id=AUTOUSE_COMPANY_UUID,
        ))
        db2 = _mock_db(last_row=SimpleNamespace(seq=1, entry_hash=e1.entry_hash))
        e2 = asyncio.run(audit(
            db2, "tokens.generated", actor_type="org_admin",
            company_id=AUTOUSE_COMPANY_UUID,
        ))
        assert e2.seq == 2
        assert e2.prev_hash == e1.entry_hash
        # La cadena completa verifica
        assert verify_audit_chain([e1, e2]).valid

    def test_no_company_goes_to_global_chain(self):
        db = _mock_db(last_row=None)
        event = asyncio.run(audit(db, "system.boot", actor_type="system"))
        assert event.chain_key == "global"

    def test_tampered_audit_event_detected(self):
        db = _mock_db(last_row=None)
        e1 = asyncio.run(audit(
            db, "assignment.created", actor_type="org_admin",
            company_id=AUTOUSE_COMPANY_UUID, meta={"name": "Q3"},
        ))
        e1.meta = {"name": "ALTERADO"}  # atacante edita la fila
        r = verify_audit_chain([e1])
        assert not r.valid
        assert "tampered_content" in r.reason


# ---------------------------------------------------------------------------
# EventAuditLog — cadena por sesión
# ---------------------------------------------------------------------------

def _audit_entries(n: int):
    return [
        SimpleNamespace(
            event_index=i,
            raw_event_type="hover_link",
            normalized_event_type="HOVER_LINK",
            normalization_status="normalized",
            payload={"k": i},
            offset_ms=i * 100,
        )
        for i in range(n)
    ]


def _rows_from(session_id, entries, ctx_hash, hashes):
    return [
        SimpleNamespace(
            session_id=session_id,
            event_index=e.event_index,
            raw_event_type=e.raw_event_type,
            normalized_event_type=e.normalized_event_type,
            normalization_status=e.normalization_status,
            payload_json=e.payload,
            offset_ms=e.offset_ms,
            context_snapshot_hash=ctx_hash,
            prev_hash=ph,
            entry_hash=eh,
        )
        for e, (ph, eh) in zip(entries, hashes)
    ]


class TestEventAuditChain:
    SID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
    CTX = "c" * 64

    def test_chain_and_verify(self):
        entries = _audit_entries(4)
        hashes = chain_event_audit_hashes(self.SID, entries, self.CTX)
        assert hashes[0][0] == GENESIS_HASH
        rows = _rows_from(self.SID, entries, self.CTX, hashes)
        assert verify_event_audit_chain(rows).valid

    def test_tampered_payload_detected(self):
        entries = _audit_entries(4)
        hashes = chain_event_audit_hashes(self.SID, entries, self.CTX)
        rows = _rows_from(self.SID, entries, self.CTX, hashes)
        rows[1].payload_json = {"k": 999}  # atacante edita el evento
        r = verify_event_audit_chain(rows)
        assert not r.valid
        assert r.first_invalid_seq == 1

    def test_deleted_row_detected(self):
        entries = _audit_entries(4)
        hashes = chain_event_audit_hashes(self.SID, entries, self.CTX)
        rows = _rows_from(self.SID, entries, self.CTX, hashes)
        del rows[2]
        assert not verify_event_audit_chain(rows).valid

    def test_empty_session_chain_valid(self):
        assert verify_event_audit_chain([]).valid


# ---------------------------------------------------------------------------
# Endpoint GET /audit/integrity
# ---------------------------------------------------------------------------

def _chained_audit_events(n: int):
    """Construye AuditEvents reales encadenados vía audit() con mocks."""
    events = []
    last = None
    for i in range(n):
        db = _mock_db(
            last_row=None if last is None
            else SimpleNamespace(seq=last.seq, entry_hash=last.entry_hash)
        )
        e = asyncio.run(audit(
            db, f"event.{i}", actor_type="org_admin",
            company_id=AUTOUSE_COMPANY_UUID,
        ))
        events.append(e)
        last = e
    return events


def _integrity_client(events):
    db = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = events
    db.execute = AsyncMock(return_value=result)
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


class TestIntegrityEndpoint:
    def teardown_method(self):
        app.dependency_overrides.pop(get_db, None)

    def test_valid_chain_200(self):
        client = _integrity_client(_chained_audit_events(3))
        body = client.get("/api/v1/audit/integrity").json()
        assert body["company_chain"]["valid"] is True
        assert body["company_chain"]["length"] == 3
        assert body["company_chain"]["chain_key"] == str(AUTOUSE_COMPANY_UUID)
        assert body["session_chain"] is None

    def test_tampered_chain_reported(self):
        events = _chained_audit_events(3)
        events[1].event_type = "event.ALTERADO"
        client = _integrity_client(events)
        body = client.get("/api/v1/audit/integrity").json()
        assert body["company_chain"]["valid"] is False
        assert body["company_chain"]["first_invalid_seq"] == 2
        assert "tampered_content" in body["company_chain"]["reason"]

    def test_bad_session_id_422(self):
        client = _integrity_client(_chained_audit_events(1))
        r = client.get("/api/v1/audit/integrity?session_id=not-a-uuid")
        assert r.status_code == 422


class TestChainKey:
    def test_company_chain_key(self):
        cid = uuid.uuid4()
        assert chain_key_for(cid) == str(cid)

    def test_global_chain_key(self):
        assert chain_key_for(None) == "global"
