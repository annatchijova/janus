"""add hash chain columns to audit_events and event_audit_logs

Revision ID: a9c1d3e5f7b2
Revises: f1a3b5c9d02e
Create Date: 2026-07-02

Hash chain tamper-evident:
  - audit_events: chain_key (una cadena por empresa; "global" sin empresa),
    seq, prev_hash, entry_hash + UNIQUE(chain_key, seq).
  - event_audit_logs: prev_hash, entry_hash (cadena por sesión, seq = event_index).

El backfill replica EXACTAMENTE la computación de hash de
backend/app/core/hash_chain.py y core/audit.py (duplicada acá a propósito:
las migraciones no importan código de la app para no romperse con refactors).
Si esa computación cambia de versión, escribir una migración nueva.
"""
from __future__ import annotations

import hashlib
import json

from alembic import op
import sqlalchemy as sa

revision = "a9c1d3e5f7b2"
down_revision = "f1a3b5c9d02e"
branch_labels = None
depends_on = None

GENESIS_HASH = "0" * 64


def _canonical_hash(payload: dict) -> str:
    canonical = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _entry_hash(seq: int, prev_hash: str, payload: dict) -> str:
    return _canonical_hash({**payload, "seq": seq, "prev_hash": prev_hash})


def upgrade() -> None:
    bind = op.get_bind()

    # ── 1. audit_events: columnas nullable para backfill ────────────────────
    op.add_column("audit_events", sa.Column("chain_key", sa.String(64), nullable=True))
    op.add_column("audit_events", sa.Column("seq", sa.Integer(), nullable=True))
    op.add_column("audit_events", sa.Column("prev_hash", sa.String(64), nullable=True))
    op.add_column("audit_events", sa.Column("entry_hash", sa.String(64), nullable=True))

    # ── 2. Backfill audit_events: cadena por company_id, orden cronológico ──
    rows = bind.execute(sa.text(
        "SELECT id, event_type, actor_type, actor_id, company_id, "
        "resource_type, resource_id, meta, created_at "
        "FROM audit_events ORDER BY created_at ASC, id ASC"
    )).mappings().all()

    chains: dict[str, tuple[int, str]] = {}  # chain_key → (last_seq, last_hash)
    for row in rows:
        chain_key = str(row["company_id"]) if row["company_id"] is not None else "global"
        last_seq, last_hash = chains.get(chain_key, (0, GENESIS_HASH))
        seq = last_seq + 1

        meta = row["meta"]
        if isinstance(meta, str):
            meta = json.loads(meta)

        payload = {
            "id": str(row["id"]),
            "chain_key": chain_key,
            "event_type": row["event_type"],
            "actor_type": row["actor_type"],
            "actor_id": row["actor_id"],
            "company_id": str(row["company_id"]) if row["company_id"] is not None else None,
            "resource_type": row["resource_type"],
            "resource_id": row["resource_id"],
            "meta": meta or {},
            "created_at": row["created_at"].isoformat(),
        }
        entry_hash = _entry_hash(seq, last_hash, payload)

        bind.execute(
            sa.text(
                "UPDATE audit_events SET chain_key=:ck, seq=:seq, "
                "prev_hash=:ph, entry_hash=:eh WHERE id=:id"
            ),
            {"ck": chain_key, "seq": seq, "ph": last_hash, "eh": entry_hash,
             "id": row["id"]},
        )
        chains[chain_key] = (seq, entry_hash)

    # ── 3. audit_events: NOT NULL + constraints ──────────────────────────────
    op.alter_column("audit_events", "chain_key", nullable=False)
    op.alter_column("audit_events", "seq", nullable=False)
    op.alter_column("audit_events", "prev_hash", nullable=False)
    op.alter_column("audit_events", "entry_hash", nullable=False)
    op.create_index("ix_audit_events_chain_key", "audit_events", ["chain_key"])
    op.create_unique_constraint("uq_audit_chain_seq", "audit_events", ["chain_key", "seq"])

    # ── 4. event_audit_logs: columnas nullable para backfill ─────────────────
    op.add_column("event_audit_logs", sa.Column("prev_hash", sa.String(64), nullable=True))
    op.add_column("event_audit_logs", sa.Column("entry_hash", sa.String(64), nullable=True))

    # ── 5. Backfill event_audit_logs: cadena por sesión, orden event_index ──
    log_rows = bind.execute(sa.text(
        "SELECT id, session_id, event_index, raw_event_type, "
        "normalized_event_type, normalization_status, payload_json, "
        "offset_ms, context_snapshot_hash "
        "FROM event_audit_logs ORDER BY session_id ASC, event_index ASC"
    )).mappings().all()

    session_chains: dict[str, str] = {}  # session_id → last_hash
    for row in log_rows:
        sid = str(row["session_id"])
        prev = session_chains.get(sid, GENESIS_HASH)

        payload_json = row["payload_json"]
        if isinstance(payload_json, str):
            payload_json = json.loads(payload_json)

        status = row["normalization_status"]
        # El enum se almacena como nombre en Postgres ("NORMALIZED"); el hash
        # usa el value ("normalized") — igual que en runtime.
        status_value = {
            "NORMALIZED": "normalized",
            "PASSTHROUGH": "passthrough",
            "DROPPED": "dropped",
        }.get(status, status)

        payload = {
            "session_id": sid,
            "event_index": row["event_index"],
            "raw_event_type": row["raw_event_type"],
            "normalized_event_type": row["normalized_event_type"],
            "normalization_status": status_value,
            "payload_json": payload_json or {},
            "offset_ms": row["offset_ms"],
            "context_snapshot_hash": row["context_snapshot_hash"],
        }
        entry_hash = _entry_hash(row["event_index"], prev, payload)

        bind.execute(
            sa.text(
                "UPDATE event_audit_logs SET prev_hash=:ph, entry_hash=:eh "
                "WHERE id=:id"
            ),
            {"ph": prev, "eh": entry_hash, "id": row["id"]},
        )
        session_chains[sid] = entry_hash

    # ── 6. event_audit_logs: NOT NULL ────────────────────────────────────────
    op.alter_column("event_audit_logs", "prev_hash", nullable=False)
    op.alter_column("event_audit_logs", "entry_hash", nullable=False)


def downgrade() -> None:
    op.drop_constraint("uq_audit_chain_seq", "audit_events", type_="unique")
    op.drop_index("ix_audit_events_chain_key", table_name="audit_events")
    op.drop_column("audit_events", "entry_hash")
    op.drop_column("audit_events", "prev_hash")
    op.drop_column("audit_events", "seq")
    op.drop_column("audit_events", "chain_key")
    op.drop_column("event_audit_logs", "entry_hash")
    op.drop_column("event_audit_logs", "prev_hash")
