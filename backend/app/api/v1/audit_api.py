"""
GET /api/v1/audit/integrity — verificación del hash chain de auditoría.

Recorre la cadena de AuditEvents de la empresa del llamante recomputando
cada entry_hash y validando el linkage (prev_hash) y la continuidad (seq).
Cualquier modificación, borrado o inserción en el log de auditoría se
reporta con el primer eslabón inválido y el motivo.

Con ?session_id=<uuid> verifica además la cadena de EventAuditLog de esa
sesión (debe pertenecer a la empresa — 404 si no, sin info leak).

Auth: Clerk JWT org:admin, scoped a la empresa del token.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.audit import (
    audit_event_payload,
    chain_key_for,
    verify_audit_chain,
    verify_event_audit_chain,
)
from ...db import get_db
from ...models.assignment import Assignment
from ...models.audit_event import AuditEvent
from ...models.company import Company
from ...models.event_audit import EventAuditLog
from ...models.session import SimulationSession
from ...models.simulation_token import SimulationToken
from .clerk_auth import require_org_admin

router = APIRouter(prefix="/audit", tags=["audit"])


class ChainErrorOut(BaseModel):
    seq: int
    kind: str                      # seq_discontinuity | broken_linkage | tampered_content
    detail: str


class ChainIntegrity(BaseModel):
    chain: str                     # "audit_events" | "event_audit_logs"
    chain_key: str
    length: int
    valid: bool
    first_invalid_seq: int | None = None
    reason: str | None = None
    # Mapa completo del daño: todos los eslabones inválidos, no solo el primero.
    errors: list[ChainErrorOut] = []


class IntegrityResponse(BaseModel):
    company_chain: ChainIntegrity
    session_chain: ChainIntegrity | None = None


@router.get("/integrity", response_model=IntegrityResponse)
async def verify_integrity(
    session_id: str | None = Query(default=None),
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> IntegrityResponse:
    """
    Verifica el hash chain del log de auditoría de la empresa.

    La verificación es una lectura pura: recomputa hashes desde el contenido
    almacenado. No modifica nada.
    """
    chain_key = chain_key_for(company.id)

    events = (await db.execute(
        select(AuditEvent)
        .where(AuditEvent.chain_key == chain_key)
        .order_by(AuditEvent.seq.asc())
    )).scalars().all()

    result = verify_audit_chain(events)
    company_chain = ChainIntegrity(
        chain="audit_events",
        chain_key=chain_key,
        length=result.length,
        valid=result.valid,
        first_invalid_seq=result.first_invalid_seq,
        reason=result.reason,
        errors=[ChainErrorOut(seq=e.seq, kind=e.kind, detail=e.detail)
                for e in result.errors],
    )

    session_chain: ChainIntegrity | None = None
    if session_id is not None:
        try:
            sid = uuid.UUID(session_id)
        except ValueError:
            raise HTTPException(status_code=422, detail=f"session_id inválido: '{session_id}'")

        # Ownership: la sesión debe pertenecer a la empresa (vía token → assignment)
        session = await db.scalar(
            select(SimulationSession)
            .join(SimulationToken, SimulationSession.token_id == SimulationToken.token)
            .join(Assignment, SimulationToken.assignment_id == Assignment.id)
            .where(SimulationSession.id == sid)
            .where(Assignment.company_id == company.id)
        )
        if session is None:
            raise HTTPException(status_code=404, detail="Sesión no encontrada.")

        rows = (await db.execute(
            select(EventAuditLog)
            .where(EventAuditLog.session_id == sid)
            .order_by(EventAuditLog.event_index.asc())
        )).scalars().all()

        sresult = verify_event_audit_chain(rows)
        session_chain = ChainIntegrity(
            chain="event_audit_logs",
            chain_key=str(sid),
            length=sresult.length,
            valid=sresult.valid,
            first_invalid_seq=sresult.first_invalid_seq,
            reason=sresult.reason,
            errors=[ChainErrorOut(seq=e.seq, kind=e.kind, detail=e.detail)
                    for e in sresult.errors],
        )

    return IntegrityResponse(
        company_chain=company_chain,
        session_chain=session_chain,
    )


_EXPORT_MAX_LIMIT = 10_000


@router.get("/export")
async def export_chain(
    from_seq: int = Query(default=1, ge=1),
    limit: int = Query(default=_EXPORT_MAX_LIMIT, ge=1, le=_EXPORT_MAX_LIMIT),
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Exporta la cadena de AuditEvents de la empresa como JSON auto-contenido,
    apto para verificación INDEPENDIENTE por un tercero.

    Cada registro incluye el contenido hasheado (payload) más los campos
    estructurales (seq, prev_hash, entry_hash, entry_hmac). Un verificador
    stdlib-only (scripts/verify_audit_chain.py) recomputa cada entry_hash desde
    el contenido y valida linkage + continuidad (+ HMAC si tiene la clave),
    sin confiar en este backend. Si el backend está comprometido, la
    verificación externa lo detecta.

    Paginación (cadenas largas): `from_seq` + `limit` (máx 10 000 por página).
    La respuesta incluye `next_from_seq` cuando quedan registros. El verificador
    externo acepta segmentos (arranca en records[0].seq); para verificación
    completa, concatenar las páginas en orden o verificar cada segmento y
    encadenar manualmente el prev_hash del primero contra la página anterior.
    """
    chain_key = chain_key_for(company.id)
    events = (await db.execute(
        select(AuditEvent)
        .where(AuditEvent.chain_key == chain_key, AuditEvent.seq >= from_seq)
        .order_by(AuditEvent.seq.asc())
        .limit(limit + 1)  # +1 para saber si hay página siguiente
    )).scalars().all()

    has_more = len(events) > limit
    events = events[:limit]

    records = []
    for e in events:
        payload = audit_event_payload(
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
        )
        records.append({
            "seq": e.seq,
            "prev_hash": e.prev_hash,
            "entry_hash": e.entry_hash,
            "entry_hmac": e.entry_hmac,
            "payload": payload,
        })

    return {
        "chain": "audit_events",
        "chain_key": chain_key,
        "genesis_hash": "0" * 64,
        "length": len(records),
        "records": records,
        "next_from_seq": (records[-1]["seq"] + 1) if (has_more and records) else None,
    }
