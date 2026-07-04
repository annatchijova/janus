"""
Endpoints de administración de assignments.

POST /api/v1/assignments                  — crear assignment
GET  /api/v1/assignments                  — listar assignments (paginado)
GET  /api/v1/assignments/{id}             — detalle de un assignment
POST /api/v1/assignments/{id}/tokens      — generar N tokens (distribución manual)

Todos requieren admin auth (Authorization: Bearer <JANUS_ADMIN_API_KEY>).

DISTRIBUCIÓN MANUAL:
  Los tokens se marcan con sent_at=now() al generarlos.
  HR descarga las URLs y las distribuye por su propio canal.
  Esto no requiere integración de email.

Ruta: app/api/v1/assignments_api.py
Registrar en main.py:
  from .api.v1 import assignments_api
  app.include_router(assignments_api.router, prefix="/api/v1")
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.audit import audit
from ...db import get_db
from ...telemetry import track
from ...rate_limit import limiter
from ...models.assignment import Assignment, AssignmentStatus
from ...models.company import Company
from ...models.simulation_token import SimulationToken
from .clerk_auth import require_org_admin

router = APIRouter(prefix="/assignments", tags=["assignments"])

# ─── Schemas ─────────────────────────────────────────────────────────────────

class AssignmentCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    case_ids: list[str] = Field(..., min_length=1)
    expires_days: int = Field(default=30, ge=1, le=365)
    max_tokens: int = Field(default=100, ge=1, le=10_000)


class AssignmentResponse(BaseModel):
    assignment_id: str
    name: str
    case_ids: list[str]
    expires_at: str          # ISO 8601
    max_tokens: int
    status: str
    tokens_issued: int
    tokens_completed: int
    created_at: str


class AssignmentListResponse(BaseModel):
    assignments: list[AssignmentResponse]
    total: int


class TokenGenerateRequest(BaseModel):
    count: int = Field(..., ge=1, le=500)
    expires_days: int | None = Field(
        default=None, ge=1, le=365,
        description="Expiry override per token. Defaults to assignment expiry."
    )


class GeneratedToken(BaseModel):
    token: str
    url: str     # URL completa lista para distribuir


class TokenGenerateResponse(BaseModel):
    assignment_id: str
    tokens: list[GeneratedToken]
    count: int


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _make_sim_url(token_uuid: uuid.UUID) -> str:
    """Construye la URL que el participante recibirá."""
    base = settings.frontend_url if hasattr(settings, "frontend_url") else ""
    return f"{base}/?token={token_uuid}"


async def _load_assignment_with_counts(
    assignment_id: uuid.UUID,
    company: Company,
    db: AsyncSession,
) -> AssignmentResponse:
    assignment = await db.scalar(
        select(Assignment)
        .where(Assignment.id == assignment_id)
        .where(Assignment.company_id == company.id)
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail="Assignment no encontrado.")

    tokens_issued = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == assignment_id)
    ) or 0

    tokens_completed = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == assignment_id)
        .where(SimulationToken.completed_at.is_not(None))
    ) or 0

    return AssignmentResponse(
        assignment_id=str(assignment.id),
        name=assignment.name,
        case_ids=assignment.case_ids,
        expires_at=assignment.expires_at.isoformat(),
        max_tokens=assignment.max_tokens,
        status=assignment.status.value,
        tokens_issued=tokens_issued,
        tokens_completed=tokens_completed,
        created_at=assignment.created_at.isoformat(),
    )


# ─── POST /assignments ────────────────────────────────────────────────────────

@router.post(
    "",
    response_model=AssignmentResponse,
    status_code=201,
)
async def create_assignment(
    body: AssignmentCreateRequest,
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> AssignmentResponse:
    """
    Crear un nuevo assignment de entrenamiento.

    `case_ids` debe ser una lista ordenada de case_ids válidos.
    El orden determina la secuencia que verá cada participante.
    """
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=body.expires_days)

    assignment = Assignment(
        id=uuid.uuid4(),
        company_id=company.id,
        name=body.name,
        case_ids=body.case_ids,
        expires_at=expires_at,
        max_tokens=body.max_tokens,
        status=AssignmentStatus.ACTIVE,
        recipient_emails=None,  # distribución manual
    )
    db.add(assignment)
    await audit(db, "assignment.created", actor_type="org_admin",
          actor_id=str(company.id),
          company_id=company.id,
          resource_type="assignment", resource_id=str(assignment.id),
          meta={"name": assignment.name, "case_ids": assignment.case_ids,
                "max_tokens": assignment.max_tokens})
    await db.commit()
    await db.refresh(assignment)

    # Telemetría de negocio sin PII.
    track("assignment.created", company_id=company.id, properties={
        "n_cases": len(assignment.case_ids), "max_tokens": assignment.max_tokens,
    })

    return AssignmentResponse(
        assignment_id=str(assignment.id),
        name=assignment.name,
        case_ids=assignment.case_ids,
        expires_at=assignment.expires_at.isoformat(),
        max_tokens=assignment.max_tokens,
        status=assignment.status.value,
        tokens_issued=0,
        tokens_completed=0,
        created_at=assignment.created_at.isoformat(),
    )


# ─── GET /assignments ─────────────────────────────────────────────────────────

@router.get(
    "",
    response_model=AssignmentListResponse,
)
async def list_assignments(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> AssignmentListResponse:
    """Listar los assignments de la empresa autenticada, por creación descendente."""
    total = await db.scalar(
        select(func.count(Assignment.id)).where(Assignment.company_id == company.id)
    ) or 0

    rows = (await db.execute(
        select(Assignment)
        .where(Assignment.company_id == company.id)
        .order_by(Assignment.created_at.desc())
        .limit(limit)
        .offset(offset)
    )).scalars().all()

    assignments = []
    for a in rows:
        tokens_issued = await db.scalar(
            select(func.count(SimulationToken.token))
            .where(SimulationToken.assignment_id == a.id)
        ) or 0
        tokens_completed = await db.scalar(
            select(func.count(SimulationToken.token))
            .where(SimulationToken.assignment_id == a.id)
            .where(SimulationToken.completed_at.is_not(None))
        ) or 0
        assignments.append(AssignmentResponse(
            assignment_id=str(a.id),
            name=a.name,
            case_ids=a.case_ids,
            expires_at=a.expires_at.isoformat(),
            max_tokens=a.max_tokens,
            status=a.status.value,
            tokens_issued=tokens_issued,
            tokens_completed=tokens_completed,
            created_at=a.created_at.isoformat(),
        ))

    return AssignmentListResponse(assignments=assignments, total=total)


# ─── GET /assignments/{id} ────────────────────────────────────────────────────

@router.get(
    "/{assignment_id}",
    response_model=AssignmentResponse,
)
async def get_assignment(
    assignment_id: str,
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> AssignmentResponse:
    try:
        aid = uuid.UUID(assignment_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="assignment_id inválido")
    return await _load_assignment_with_counts(aid, company, db)


# ─── POST /assignments/{id}/tokens ────────────────────────────────────────────

@router.post(
    "/{assignment_id}/tokens",
    response_model=TokenGenerateResponse,
    status_code=201,
)
@limiter.limit("5/minute")
async def generate_tokens(
    request: Request,
    assignment_id: str,
    body: TokenGenerateRequest,
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> TokenGenerateResponse:
    """
    Generar N tokens para distribución manual.

    Los tokens se marcan con sent_at=now() inmediatamente — asumimos que
    HR los distribuirá por su propio canal (email, Slack, etc.).

    Verifica que no se supere el max_tokens del assignment.
    """
    try:
        aid = uuid.UUID(assignment_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="assignment_id inválido")

    assignment = await db.scalar(
        select(Assignment)
        .where(Assignment.id == aid)
        .where(Assignment.company_id == company.id)
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail="Assignment no encontrado.")
    if assignment.status != AssignmentStatus.ACTIVE:
        raise HTTPException(status_code=409, detail="El assignment no está activo.")

    # Verificar capacidad restante
    already_issued = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == aid)
    ) or 0

    remaining = assignment.max_tokens - already_issued
    if body.count > remaining:
        raise HTTPException(
            status_code=409,
            detail=(
                f"El assignment tiene {remaining} cupo(s) restante(s). "
                f"Solicitados: {body.count}."
            ),
        )

    now = datetime.now(timezone.utc)

    # Token expiry: override o heredar del assignment
    if body.expires_days is not None:
        token_expires = now + timedelta(days=body.expires_days)
        # No puede exceder el assignment expiry
        token_expires = min(token_expires, assignment.expires_at)
    else:
        token_expires = assignment.expires_at

    # Generar tokens en batch
    new_tokens: list[SimulationToken] = []
    for _ in range(body.count):
        t = SimulationToken(
            token=uuid.uuid4(),
            assignment_id=aid,
            sent_at=now,        # distribución manual → sent inmediatamente
            expires_at=token_expires,
        )
        db.add(t)
        new_tokens.append(t)

    await audit(db, "tokens.generated", actor_type="org_admin",
          actor_id=str(company.id),
          company_id=company.id,
          resource_type="assignment", resource_id=assignment_id,
          meta={"count": len(new_tokens), "expires_days": body.expires_days})
    await db.commit()

    return TokenGenerateResponse(
        assignment_id=assignment_id,
        count=len(new_tokens),
        tokens=[
            GeneratedToken(
                token=str(t.token),
                url=_make_sim_url(t.token),
            )
            for t in new_tokens
        ],
    )
