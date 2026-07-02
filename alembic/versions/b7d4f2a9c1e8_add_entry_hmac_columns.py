"""add entry_hmac columns to audit_events and event_audit_logs

Revision ID: b7d4f2a9c1e8
Revises: a9c1d3e5f7b2
Create Date: 2026-07-02

Anclaje HMAC keyed del hash chain: entry_hmac = HMAC-SHA256(JANUS_HMAC_KEY,
entry_hash). Columna nullable — NULL cuando no hay clave configurada (modo
hash-only). Detecta al atacante con acceso de escritura a la DB que recomputa
toda la cadena: SHA-256 puro es recomputable sin la clave, HMAC no.

Backfill: si JANUS_HMAC_KEY (hex) o JANUS_HMAC_KEY_FILE está en el entorno al
correr la migración, se computa el entry_hmac de las filas existentes desde su
entry_hash. Sin clave, quedan NULL. La computación HMAC se duplica acá a
propósito (las migraciones no importan código de la app para no romperse con
refactors); si cambia, escribir una migración nueva.
"""
from __future__ import annotations

import hmac
import os
from pathlib import Path

from alembic import op
import sqlalchemy as sa

revision = "b7d4f2a9c1e8"
down_revision = "a9c1d3e5f7b2"
branch_labels = None
depends_on = None


def _resolve_hmac_key() -> bytes | None:
    key_hex = os.getenv("JANUS_HMAC_KEY", "").strip()
    if key_hex:
        try:
            return bytes.fromhex(key_hex)
        except ValueError:
            pass
    key_file = os.getenv("JANUS_HMAC_KEY_FILE", "").strip()
    if key_file and Path(key_file).is_file():
        return Path(key_file).read_bytes().strip()
    return None


def _entry_hmac(key: bytes, entry_hash: str) -> str:
    return hmac.new(key, entry_hash.encode(), "sha256").hexdigest()


def upgrade() -> None:
    op.add_column("audit_events", sa.Column("entry_hmac", sa.String(64), nullable=True))
    op.add_column("event_audit_logs", sa.Column("entry_hmac", sa.String(64), nullable=True))

    key = _resolve_hmac_key()
    if key is None:
        # Sin clave: columnas quedan NULL (modo hash-only). Nada que backfillear.
        return

    bind = op.get_bind()
    for table in ("audit_events", "event_audit_logs"):
        rows = bind.execute(
            sa.text(f"SELECT id, entry_hash FROM {table}")
        ).mappings().all()
        for row in rows:
            bind.execute(
                sa.text(f"UPDATE {table} SET entry_hmac = :h WHERE id = :id"),
                {"h": _entry_hmac(key, row["entry_hash"]), "id": row["id"]},
            )


def downgrade() -> None:
    op.drop_column("event_audit_logs", "entry_hmac")
    op.drop_column("audit_events", "entry_hmac")
