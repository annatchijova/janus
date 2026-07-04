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
import json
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
    compute_entry_hmac,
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

    def test_accumulates_all_errors_not_just_first(self):
        # Dos eslabones alterados en posiciones distintas: ambos reportados.
        links = _build_links(6)
        for idx in (1, 4):
            links[idx] = ChainLink(
                seq=links[idx].seq, prev_hash=links[idx].prev_hash,
                entry_hash=links[idx].entry_hash,
                payload={"data": f"ALTERADO-{idx}"},
            )
        r = verify_chain(links)
        assert not r.valid
        # first_invalid_seq/reason mantienen compat (primer error)
        assert r.first_invalid_seq == 2
        # errors contiene el mapa completo
        tampered = [e for e in r.errors if e.kind == "tampered_content"]
        assert {e.seq for e in tampered} == {2, 5}

    def test_valid_chain_has_no_errors(self):
        r = verify_chain(_build_links(4))
        assert r.valid and r.errors == ()


def _build_keyed_links(n: int, key: bytes) -> list[ChainLink]:
    links = []
    prev = GENESIS_HASH
    for seq in range(1, n + 1):
        payload = {"data": f"evento-{seq}"}
        eh = compute_entry_hash(seq, prev, payload)
        links.append(ChainLink(
            seq=seq, prev_hash=prev, entry_hash=eh, payload=payload,
            entry_hmac=compute_entry_hmac(key, eh),
        ))
        prev = eh
    return links


class TestHmacAnchoring:
    KEY = b"k" * 32
    OTHER = b"x" * 32

    def test_valid_keyed_chain(self):
        r = verify_chain(_build_keyed_links(4, self.KEY), hmac_key=self.KEY)
        assert r.valid

    def test_hash_only_still_verifies_without_key(self):
        # Sin pasar clave, la verificación estructural ignora el HMAC.
        r = verify_chain(_build_keyed_links(4, self.KEY))
        assert r.valid

    def test_missing_hmac_detected_when_key_required(self):
        links = _build_links(3)  # sin entry_hmac
        r = verify_chain(links, hmac_key=self.KEY)
        assert not r.valid
        assert all(e.kind == "hmac_failure" for e in r.errors)
        assert len(r.errors) == 3

    def test_full_recompute_without_key_detected_by_hmac(self):
        # Atacante edita el contenido y recomputa TODA la cadena (hashes
        # consistentes) pero firma con otra clave (no tiene la del servidor).
        links = _build_links(4)
        forged = []
        prev = GENESIS_HASH
        for link in links:
            payload = dict(link.payload)
            eh = compute_entry_hash(link.seq, prev, payload)
            forged.append(ChainLink(
                seq=link.seq, prev_hash=prev, entry_hash=eh, payload=payload,
                entry_hmac=compute_entry_hmac(self.OTHER, eh),
            ))
            prev = eh
        # Sin clave: estructura válida (límite del hash puro).
        assert verify_chain(forged).valid
        # Con la clave del servidor: el HMAC delata la recomputación.
        r = verify_chain(forged, hmac_key=self.KEY)
        assert not r.valid
        assert any(e.kind == "hmac_failure" for e in r.errors)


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
            entry_hmac=hm,
        )
        for e, (ph, eh, hm) in zip(entries, hashes)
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


# ---------------------------------------------------------------------------
# Endpoint GET /audit/export — paginación
# ---------------------------------------------------------------------------

class TestExportPagination:
    """
    El export debe paginar cadenas largas (from_seq/limit) sin romper el
    contrato del verificador externo, que acepta segmentos (arranca en
    records[0].seq). El mock devuelve todos los eventos; el slicing en Python
    (limit+1 → has_more → [:limit]) es lo que se verifica acá.
    """

    def teardown_method(self):
        app.dependency_overrides.pop(get_db, None)

    def test_default_full_export_no_next(self):
        client = _integrity_client(_chained_audit_events(3))
        body = client.get("/api/v1/audit/export").json()
        assert body["length"] == 3
        assert [r["seq"] for r in body["records"]] == [1, 2, 3]
        assert body["next_from_seq"] is None

    def test_limit_slices_and_reports_next(self):
        client = _integrity_client(_chained_audit_events(5))
        body = client.get("/api/v1/audit/export?limit=2").json()
        assert body["length"] == 2
        assert [r["seq"] for r in body["records"]] == [1, 2]
        assert body["next_from_seq"] == 3

    def test_limit_zero_rejected(self):
        client = _integrity_client(_chained_audit_events(1))
        assert client.get("/api/v1/audit/export?limit=0").status_code == 422



# ---------------------------------------------------------------------------
# Verificador externo standalone (scripts/verify_audit_chain.py)
# ---------------------------------------------------------------------------

def _export_from_events(events) -> dict:
    """Replica el formato de GET /api/v1/audit/export desde AuditEvents."""
    from backend.app.core.audit import audit_event_payload
    records = []
    for e in events:
        payload = audit_event_payload(
            event_id=e.id, chain_key=e.chain_key, event_type=e.event_type,
            actor_type=e.actor_type, actor_id=e.actor_id, company_id=e.company_id,
            resource_type=e.resource_type, resource_id=e.resource_id,
            meta=e.meta or {}, created_at=e.created_at,
        )
        records.append({
            "seq": e.seq, "prev_hash": e.prev_hash, "entry_hash": e.entry_hash,
            "entry_hmac": e.entry_hmac, "payload": payload,
        })
    return {"chain": "audit_events", "chain_key": events[0].chain_key,
            "genesis_hash": "0" * 64, "length": len(records), "records": records}


def _run_external_verifier(export: dict, tmp_path, *extra_args):
    import os as _os
    import subprocess
    import sys as _sys
    from pathlib import Path as _Path
    script = _Path(__file__).resolve().parents[1] / "scripts" / "verify_audit_chain.py"
    f = tmp_path / "export.json"
    f.write_text(json.dumps(export, default=str), encoding="utf-8")
    # Env sin JANUS_HMAC_KEY*: la clave solo llega al verificador por flags,
    # para que "sin clave" sea determinista aunque el test la haya seteado
    # in-process (para que audit() firme).
    env = {k: v for k, v in _os.environ.items()
           if k not in ("JANUS_HMAC_KEY", "JANUS_HMAC_KEY_FILE")}
    return subprocess.run(
        [_sys.executable, str(script), str(f), *extra_args],
        capture_output=True, text=True, env=env,
    )


class TestExternalVerifier:
    def test_valid_chain_exit_0(self, tmp_path):
        export = _export_from_events(_chained_audit_events(3))
        r = _run_external_verifier(export, tmp_path)
        assert r.returncode == 0, r.stdout
        assert "CHAIN VERIFIED" in r.stdout

    def test_tampered_content_exit_1(self, tmp_path):
        export = _export_from_events(_chained_audit_events(3))
        # Atacante edita el contenido de un evento sin recomputar el hash.
        export["records"][1]["payload"]["event_type"] = "event.ALTERADO"
        r = _run_external_verifier(export, tmp_path)
        assert r.returncode == 1
        assert "tampered_content" in r.stdout

    def test_deleted_record_exit_1(self, tmp_path):
        export = _export_from_events(_chained_audit_events(4))
        del export["records"][2]  # borra un eslabón
        r = _run_external_verifier(export, tmp_path)
        assert r.returncode == 1

    def test_hmac_recompute_without_key_detected(self, tmp_path, monkeypatch):
        # Cadena firmada con clave; atacante recomputa todo con OTRA clave.
        key = "ab" * 32
        monkeypatch.setenv("JANUS_HMAC_KEY", key)
        events = _chained_audit_events(3)  # ahora audit() firma con la clave
        export = _export_from_events(events)
        # Atacante edita y recomputa hashes + hmac con clave equivocada
        from backend.app.core.hash_chain import compute_entry_hash, compute_entry_hmac
        wrong = b"\x99" * 32
        prev = "0" * 64
        for rec in export["records"]:
            rec["payload"]["event_type"] = "forged"
            eh = compute_entry_hash(rec["seq"], prev, rec["payload"])
            rec["prev_hash"] = prev
            rec["entry_hash"] = eh
            rec["entry_hmac"] = compute_entry_hmac(wrong, eh)
            prev = eh
        # Con la clave del servidor, el verificador externo detecta el HMAC falso.
        r = _run_external_verifier(export, tmp_path, "--hmac-key-hex", key)
        assert r.returncode == 1
        assert "hmac_failure" in r.stdout
        # Sin clave, la estructura recomputada pasa (límite documentado).
        r2 = _run_external_verifier(export, tmp_path)
        assert r2.returncode == 0

    def test_paginated_segment_verifies(self, tmp_path):
        """Un segmento exportado con from_seq>1 (paginación) verifica OK:
        el script ancla expected_prev en el prev_hash declarado del primer
        registro y lo reporta como NOTE (el linkage inter-página se chequea
        comparando contra el entry_hash final de la página anterior)."""
        events = _chained_audit_events(5)
        export = _export_from_events(events[2:])   # seq 3..5
        r = _run_external_verifier(export, tmp_path)
        assert r.returncode == 0, r.stdout
        assert "Segmento desde seq=3" in r.stdout
        assert "CHAIN VERIFIED" in r.stdout

    def test_paginated_segment_tamper_detected(self, tmp_path):
        """Tampering DENTRO del segmento se detecta igual que en la cadena
        completa — el anclaje del primer prev_hash no debilita el contenido."""
        events = _chained_audit_events(5)
        export = _export_from_events(events[2:])
        export["records"][1]["payload"]["event_type"] = "event.ALTERADO"
        r = _run_external_verifier(export, tmp_path)
        assert r.returncode == 1
        assert "tampered_content" in r.stdout
