"""
GET /api/v1/insights/trends — evolución de la empresa entre assignments.

La pregunta que responde: ¿mejoró el proceso después del refuerzo?
Cada punto es un assignment (orden cronológico) con sus tasas agregadas.
Comparando evaluaciones sucesivas se ve la tendencia de la cohorte:
tasa de caída, sobre-reacción, brecha de silencio, DIUCP promedio.

PRIVACIDAD: mismos invariantes que insights/org-report — agregados de
cohorte, guardia de mínimo por assignment (los que no llegan al mínimo
aparecen solo con participación, sin métricas), cero datos individuales.

NOTA de ruta: vive bajo /insights (no /assignments/trends) porque
GET /assignments/{assignment_id} capturaría el literal "trends".
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_db
from ...models.assignment import Assignment
from ...models.company import Company
from .assignment_metrics import collect_assignment_metrics
from .clerk_auth import require_org_admin

router = APIRouter(prefix="/insights", tags=["insights"])


class TrendPoint(BaseModel):
    assignment_id: str
    assignment_name: str
    created_at: str              # ISO 8601
    sessions_scored: int
    # Excluidas del denominador por branch indecidible; ver core/branch_resolution.
    sessions_excluded_ambiguous: int = 0
    cohort_meets_minimum: bool
    privacy_hold: bool = False   # True: cohorte casi-idéntica a otro assignment ya reportado

    # Solo con cohorte suficiente y sin privacy_hold; "0" en cualquier otro caso
    fall_rate: str               # COMPROMETIDO / scored
    over_reaction_rate: str      # SOBRE_REACCION / scored
    paralysis_rate: str          # PARALISIS_OPERACIONAL / scored
    silence_gap_rate: str
    avg_diucp: str
    avg_verification_depth: str


class TrendsResponse(BaseModel):
    company_assignments: int
    points: list[TrendPoint]     # orden cronológico ascendente


@router.get("/trends", response_model=TrendsResponse)
async def get_company_trends(
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> TrendsResponse:
    """
    Serie temporal de métricas agregadas por assignment de la empresa.

    Requiere Clerk JWT org:admin. Scoped a la empresa del token.
    """
    assignments = (await db.execute(
        select(Assignment)
        .where(Assignment.company_id == company.id)
        .order_by(Assignment.created_at.asc())
    )).scalars().all()

    points: list[TrendPoint] = []
    for a in assignments:
        m = await collect_assignment_metrics(db, a.id, company.id)
        points.append(TrendPoint(
            assignment_id=str(a.id),
            assignment_name=a.name,
            created_at=a.created_at.isoformat() if a.created_at else "",
            sessions_scored=m.sessions_scored,
            sessions_excluded_ambiguous=m.sessions_excluded_ambiguous,
            cohort_meets_minimum=m.cohort_meets_minimum,
            privacy_hold=m.privacy_hold,
            fall_rate=str(m.profile_rate("COMPROMETIDO")),
            over_reaction_rate=str(m.profile_rate("SOBRE_REACCION")),
            paralysis_rate=str(m.profile_rate("PARALISIS_OPERACIONAL")),
            silence_gap_rate=str(m.silence_gap_rate),
            avg_diucp=str(m.avg_diucp),
            avg_verification_depth=str(m.avg_verification_depth),
        ))

    return TrendsResponse(
        company_assignments=len(points),
        points=points,
    )
