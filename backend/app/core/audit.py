"""
Audit event writer — append-only con hash chain tamper-evident.

Usage:
    from ..core.audit import audit
    await audit(db, "assignment.created", actor_type="org_admin",
                actor_id=company.clerk_org_id, company_id=company.id,
                resource_type="assignment", resource_id=str(assignment.id),
                meta={"name": assignment.name})
    await db.commit()   # commit includes the audit row

The caller must commit (or the event rolls back with the action — intentional).

HASH CHAIN:
  - Una cadena por empresa (chain_key = str(company_id)); eventos sin
    empresa van a la cadena "global".
  - Cada evento incluye prev_hash del anterior y entry_hash propio
    (sha256 del contenido canónico + seq + prev_hash).
  - Modificar/borrar/insertar un evento rompe la cadena de forma
    verificable — ver verify_audit_chain y GET /api/v1/audit/integrity.
  - Concurrencia: advisory lock por cadena en Postgres (serializa
    appenders dentro de la transacción) + UNIQUE(chain_key, seq) como
    backstop en cualquier motor.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Sequence

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.audit_event import AuditEvent
from .hash_chain import (
    GENESIS_HASH,
    ChainLink,
    ChainVerification,
    compute_entry_hash,
    compute_entry_hmac,
    resolve_hmac_key,
    verify_chain,
)

GLOBAL_CHAIN_KEY = "global"


def chain_key_for(company_id: uuid.UUID | None) -> str:
    return str(company_id) if company_id is not None else GLOBAL_CHAIN_KEY


def audit_event_payload(
    *,
    event_id: uuid.UUID,
    chain_key: str,
    event_type: str,
    actor_type: str,
    actor_id: str | None,
    company_id: uuid.UUID | None,
    resource_type: str | None,
    resource_id: str | None,
    meta: dict[str, Any],
    created_at: datetime,
) -> dict[str, Any]:
    """
    Contenido hasheado de un AuditEvent (sin seq/prev_hash — los agrega
    compute_entry_hash). Cualquier cambio acá invalida cadenas existentes:
    versionar con cuidado y backfillear por migración.
    """
    return {
        "id": str(event_id),
        "chain_key": chain_key,
        "event_type": event_type,
        "actor_type": actor_type,
        "actor_id": actor_id,
        "company_id": str(company_id) if company_id is not None else None,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "meta": meta,
        "created_at": created_at.isoformat(),
    }


async def _lock_chain(db: AsyncSession, chain_key: str) -> None:
    """
    Advisory lock transaccional por cadena (solo Postgres). Serializa
    appenders concurrentes al mismo chain_key; se libera en commit/rollback.
    En otros motores (o mocks de test) no hace nada — el UNIQUE es backstop.
    """
    try:
        bind = db.get_bind()
        dialect = getattr(getattr(bind, "dialect", None), "name", "")
    except Exception:  # pylint: disable=broad-except
        dialect = ""
    if dialect == "postgresql":
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": chain_key},
        )


async def audit(
    db: AsyncSession,
    event_type: str,
    *,
    actor_type: str,
    actor_id: str | None = None,
    company_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> AuditEvent:
    """
    Append de un AuditEvent al final de la cadena de su empresa.

    Does NOT commit — the caller owns the transaction boundary.
    The event is rolled back if the enclosing transaction fails.
    """
    chain_key = chain_key_for(company_id)
    await _lock_chain(db, chain_key)

    last = (await db.execute(
        select(AuditEvent.seq, AuditEvent.entry_hash)
        .where(AuditEvent.chain_key == chain_key)
        .order_by(AuditEvent.seq.desc())
        .limit(1)
    )).first()

    if last is None:
        seq, prev_hash = 1, GENESIS_HASH
    else:
        seq, prev_hash = last.seq + 1, last.entry_hash

    event_id = uuid.uuid4()
    created_at = datetime.now(timezone.utc)
    meta = meta or {}

    payload = audit_event_payload(
        event_id=event_id,
        chain_key=chain_key,
        event_type=event_type,
        actor_type=actor_type,
        actor_id=actor_id,
        company_id=company_id,
        resource_type=resource_type,
        resource_id=resource_id,
        meta=meta,
        created_at=created_at,
    )
    entry_hash = compute_entry_hash(seq, prev_hash, payload)
    hmac_key = resolve_hmac_key()
    entry_hmac = compute_entry_hmac(hmac_key, entry_hash) if hmac_key else None

    event = AuditEvent(
        id=event_id,
        event_type=event_type,
        actor_type=actor_type,
        actor_id=actor_id,
        company_id=company_id,
        resource_type=resource_type,
        resource_id=resource_id,
        meta=meta,
        created_at=created_at,
        chain_key=chain_key,
        seq=seq,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
        entry_hmac=entry_hmac,
    )
    db.add(event)
    return event


# ---------------------------------------------------------------------------
# Hash chain de EventAuditLog — una cadena por sesión
# ---------------------------------------------------------------------------

def event_audit_payload(
    *,
    session_id: uuid.UUID,
    event_index: int,
    raw_event_type: str,
    normalized_event_type: str | None,
    normalization_status: str,
    payload_json: dict[str, Any],
    offset_ms: int,
    context_snapshot_hash: str,
) -> dict[str, Any]:
    """Contenido hasheado de una fila de EventAuditLog (sin seq/prev_hash)."""
    return {
        "session_id": str(session_id),
        "event_index": event_index,
        "raw_event_type": raw_event_type,
        "normalized_event_type": normalized_event_type,
        "normalization_status": normalization_status,
        "payload_json": payload_json,
        "offset_ms": offset_ms,
        "context_snapshot_hash": context_snapshot_hash,
    }


def chain_event_audit_hashes(
    session_id: uuid.UUID,
    entries: Sequence[Any],
    context_snapshot_hash: str,
) -> list[tuple[str, str, str | None]]:
    """
    Computa (prev_hash, entry_hash, entry_hmac) para cada AuditEntry de una
    sesión, en orden de event_index. Se llama al crear las filas — la cadena
    nace completa dentro de la transacción de la sesión. entry_hmac es None si
    no hay JANUS_HMAC_KEY configurada.

    entries: AuditEntry de event_processing (event_index, raw_event_type,
    normalized_event_type, normalization_status, payload, offset_ms).
    """
    hmac_key = resolve_hmac_key()
    hashes: list[tuple[str, str, str | None]] = []
    prev = GENESIS_HASH
    for entry in entries:
        payload = event_audit_payload(
            session_id=session_id,
            event_index=entry.event_index,
            raw_event_type=entry.raw_event_type,
            normalized_event_type=entry.normalized_event_type,
            normalization_status=entry.normalization_status,
            payload_json=entry.payload,
            offset_ms=entry.offset_ms,
            context_snapshot_hash=context_snapshot_hash,
        )
        entry_hash = compute_entry_hash(entry.event_index, prev, payload)
        entry_hmac = compute_entry_hmac(hmac_key, entry_hash) if hmac_key else None
        hashes.append((prev, entry_hash, entry_hmac))
        prev = entry_hash
    return hashes


def verify_event_audit_chain(rows: Sequence[Any]) -> ChainVerification:
    """
    Verifica la cadena de EventAuditLog de una sesión, ordenada por
    event_index asc. rows: instancias de EventAuditLog. Verifica HMAC si hay
    JANUS_HMAC_KEY configurada.
    """
    links = [
        ChainLink(
            seq=r.event_index,
            prev_hash=r.prev_hash,
            entry_hash=r.entry_hash,
            entry_hmac=getattr(r, "entry_hmac", None),
            payload=event_audit_payload(
                session_id=r.session_id,
                event_index=r.event_index,
                raw_event_type=r.raw_event_type,
                normalized_event_type=r.normalized_event_type,
                normalization_status=(
                    r.normalization_status.value
                    if hasattr(r.normalization_status, "value")
                    else str(r.normalization_status)
                ),
                payload_json=r.payload_json or {},
                offset_ms=r.offset_ms,
                context_snapshot_hash=r.context_snapshot_hash,
            ),
        )
        for r in rows
    ]
    first_seq = links[0].seq if links else 0
    return verify_chain(links, first_seq=first_seq, hmac_key=resolve_hmac_key())


def verify_audit_chain(events: Sequence[AuditEvent]) -> ChainVerification:
    """
    Verifica una cadena de AuditEvents ya cargada, ordenada por seq asc.

    Recomputa cada entry_hash desde el contenido almacenado y valida
    linkage + continuidad (+ HMAC si hay JANUS_HMAC_KEY). Puro — no toca la DB.
    """
    links = [
        ChainLink(
            seq=e.seq,
            prev_hash=e.prev_hash,
            entry_hash=e.entry_hash,
            entry_hmac=getattr(e, "entry_hmac", None),
            payload=audit_event_payload(
                event_id=e.id,
                chain_key=e.chain_key,
                event_type=e.event_type,
                actor_type=e.actor_type,
                actor_id=e.actor_id,
                company_id=e.company_id,
                resource_type=e.resource_type,
                resource_id=e.resource_id,
                meta=e.meta or {},
                created_at=e.created_at,
            ),
        )
        for e in events
    ]
    return verify_chain(links, hmac_key=resolve_hmac_key())
