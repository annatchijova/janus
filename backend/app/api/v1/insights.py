"""
GET /api/v1/assignments/{assignment_id}/insights

Métricas agregadas para el dashboard de HR. Nunca expone datos individuales.

PRIVACIDAD:
  - Solo retorna métricas si sessions_scored >= cohort_min_size (settings).
  - Si el cohort es muy pequeño, retorna cohort_meets_minimum=False y
    los campos de métricas vacíos. El HR ve que faltan respuestas, no quién.
  - Guardia de intersección (core/cohort_privacy.py): si esta cohorte
    difiere de la de OTRO assignment ya liberado de la misma empresa en
    menos de cohort_min_size sesiones, retorna privacy_hold=True y los
    campos de métricas vacíos aunque cohort_meets_minimum sea True — evita
    de-anonimizar a alguien por resta entre dos reportes "conformes".
  - No hay campo de token o user_id en la respuesta. El token IS the identity.

CONTRATO DE TIPOS:
  - Todos los promedios son Decimal, nunca float.
  - Las tasas (fall_rate, silence_gap_rate) son Decimal(0.00–1.00).
  - Las conteos son int.

La agregación SQL vive en assignment_metrics.py (compartida con org-report).
Este módulo solo mapea AssignmentMetrics → InsightsResponse.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_db
from ...models.assignment import Assignment
from ...models.company import Company
from .assignment_metrics import collect_assignment_metrics
from .clerk_auth import require_org_admin

router = APIRouter(prefix="/assignments", tags=["insights"])

# ─── Schemas ─────────────────────────────────────────────────────────────────

class CaseInsight(BaseModel):
    case_id: str
    sessions_count: int
    profile_distribution: dict[str, int]
    avg_diucp: str               # Decimal como string
    fall_rate: str               # Decimal 0.00–1.00: % COMPROMETIDO / total
    silence_gap_count: int       # sesiones con silent_system_failure=True
    silence_gap_rate: str        # Decimal: silence_gap_count / sessions_count

class InsightsResponse(BaseModel):
    assignment_id: str
    assignment_name: str

    # Participación
    tokens_issued: int
    tokens_redeemed: int
    tokens_completed: int
    sessions_scored: int

    # Guardia de privacidad — cohorte chica
    cohort_meets_minimum: bool
    cohort_min_size: int

    # Guardia de privacidad — intersección con otra cohorte de la empresa
    privacy_hold: bool = False
    privacy_hold_reason: str | None = None

    # Métricas globales — vacías si cohort_meets_minimum=False o privacy_hold=True
    profile_distribution: dict[str, int]
    risk_tier_distribution: dict[str, int]
    avg_diucp: str
    avg_verification_depth: str  # Decimal
    silence_gap_count: int
    silence_gap_rate: str        # Decimal

    # Desglose por caso
    case_insights: list[CaseInsight]

# ─── Endpoint ─────────────────────────────────────────────────────────────────

@router.get(
    "/{assignment_id}/insights",
    response_model=InsightsResponse,
)
async def get_assignment_insights(
    assignment_id: str,
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> InsightsResponse:
    """
    Métricas agregadas de un assignment para el dashboard de HR.

    Requiere Clerk JWT con rol org:admin. Scoped a la empresa del token.
    Nunca expone datos individuales. Aplica guardia de cohort mínimo.
    """
    # 1. Validar y cargar el assignment — scoped a la empresa del JWT
    try:
        aid = uuid.UUID(assignment_id)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"assignment_id inválido: '{assignment_id}'")

    assignment = await db.scalar(
        select(Assignment)
        .where(Assignment.id == aid)
        .where(Assignment.company_id == company.id)
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail=f"Assignment '{assignment_id}' no encontrado.")

    # 2. Agregación compartida (aplica la guardia de cohorte internamente)
    m = await collect_assignment_metrics(db, aid, company.id)

    return InsightsResponse(
        assignment_id=assignment_id,
        assignment_name=assignment.name,
        tokens_issued=m.tokens_issued,
        tokens_redeemed=m.tokens_redeemed,
        tokens_completed=m.tokens_completed,
        sessions_scored=m.sessions_scored,
        cohort_meets_minimum=m.cohort_meets_minimum,
        cohort_min_size=m.cohort_min_size,
        privacy_hold=m.privacy_hold,
        privacy_hold_reason=m.privacy_hold_reason,
        profile_distribution=m.profile_distribution,
        risk_tier_distribution=m.risk_tier_distribution,
        avg_diucp=str(m.avg_diucp),
        avg_verification_depth=str(m.avg_verification_depth),
        silence_gap_count=m.silence_gap_count,
        silence_gap_rate=str(m.silence_gap_rate),
        case_insights=[
            CaseInsight(
                case_id=c.case_id,
                sessions_count=c.sessions_count,
                profile_distribution=c.profile_distribution,
                avg_diucp=str(c.avg_diucp),
                fall_rate=str(c.fall_rate),
                silence_gap_count=c.silence_gap_count,
                silence_gap_rate=str(c.silence_gap_rate),
            )
            for c in m.case_metrics
        ],
    )
