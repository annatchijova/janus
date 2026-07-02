"""
GET /api/v1/assignments/{assignment_id}/insights

Métricas agregadas para el dashboard de HR. Nunca expone datos individuales.

PRIVACIDAD:
  - Solo retorna métricas si sessions_scored >= cohort_min_size (settings).
  - Si el cohort es muy pequeño, retorna cohort_meets_minimum=False y
    los campos de métricas vacíos. El HR ve que faltan respuestas, no quién.
  - No hay campo de token o user_id en la respuesta. El token IS the identity.

CONTRATO DE TIPOS:
  - Todos los promedios son Decimal, nunca float.
  - Las tasas (fall_rate, silence_gap_rate) son Decimal(0.00–1.00).
  - Las conteos son int.

Ruta: app/api/v1/insights.py
Registrar en main.py:
  from .api.v1 import insights
  app.include_router(insights.router, prefix="/api/v1")
"""
from __future__ import annotations

import uuid
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import Integer, select, func, cast
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...db import get_db
from ...models.assignment import Assignment
from ...models.company import Company
from ...models.simulation_token import SimulationToken
from ...models.session import BehavioralProfile, SessionStatus, SimulationSession
from ...core.risk_tier import tier_from_diucp
from .clerk_auth import require_org_admin

router = APIRouter(prefix="/assignments", tags=["insights"])

_SCORED_STATUSES = [
    SessionStatus.SCORED,
    SessionStatus.REPORTED,
    SessionStatus.COMPLETED,
]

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

    # Guardia de privacidad
    cohort_meets_minimum: bool
    cohort_min_size: int

    # Métricas globales — vacías si cohort_meets_minimum=False
    profile_distribution: dict[str, int]
    risk_tier_distribution: dict[str, int]
    avg_diucp: str
    avg_verification_depth: str  # Decimal
    silence_gap_count: int
    silence_gap_rate: str        # Decimal

    # Desglose por caso
    case_insights: list[CaseInsight]

# ─── Helpers ─────────────────────────────────────────────────────────────────

def _to_decimal(val: object, default: str = "0") -> Decimal:
    """Convierte avg() de SQLAlchemy a Decimal. Nunca float en el resultado."""
    if val is None:
        return Decimal(default)
    return Decimal(str(val)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

def _rate(numerator: int, denominator: int) -> Decimal:
    """Tasa como Decimal. Retorna 0 si denominador es 0."""
    if denominator == 0:
        return Decimal("0")
    return (Decimal(numerator) / Decimal(denominator)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )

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

    # 2. Subquery: todos los tokens de este assignment
    token_subq = (
        select(SimulationToken.token)
        .where(SimulationToken.assignment_id == aid)
        .scalar_subquery()
    )

    # 3. Contadores de participación — push al DB, no al app
    tokens_issued = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == aid)
    ) or 0

    tokens_redeemed = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == aid)
        .where(SimulationToken.redeemed_at.is_not(None))
    ) or 0

    tokens_completed = await db.scalar(
        select(func.count(SimulationToken.token))
        .where(SimulationToken.assignment_id == aid)
        .where(SimulationToken.completed_at.is_not(None))
    ) or 0

    sessions_scored = await db.scalar(
        select(func.count(SimulationSession.id))
        .where(SimulationSession.token_id.in_(token_subq))
        .where(SimulationSession.status.in_(_SCORED_STATUSES))
    ) or 0

    # 4. Guardia de privacidad
    cohort_min = settings.cohort_min_size
    cohort_ok = sessions_scored >= cohort_min

    if not cohort_ok:
        return InsightsResponse(
            assignment_id=assignment_id,
            assignment_name=assignment.name,
            tokens_issued=tokens_issued,
            tokens_redeemed=tokens_redeemed,
            tokens_completed=tokens_completed,
            sessions_scored=sessions_scored,
            cohort_meets_minimum=False,
            cohort_min_size=cohort_min,
            profile_distribution={},
            risk_tier_distribution={},
            avg_diucp="0",
            avg_verification_depth="0",
            silence_gap_count=0,
            silence_gap_rate="0",
            case_insights=[],
        )

    # 5. Distribución de perfiles — conteo en DB
    profile_rows = (await db.execute(
        select(
            SimulationSession.behavioral_profile,
            func.count().label("n"),
        )
        .where(SimulationSession.token_id.in_(token_subq))
        .where(SimulationSession.status.in_(_SCORED_STATUSES))
        .where(SimulationSession.behavioral_profile.is_not(None))
        .group_by(SimulationSession.behavioral_profile)
    )).all()

    profile_distribution: dict[str, int] = {
        row.behavioral_profile.value: row.n
        for row in profile_rows
        if row.behavioral_profile is not None
    }

    # 6. Distribución de risk tiers — derivada de diucp, calculada en DB
    #    Usamos rangos de umbral de settings para consistencia con scoring.py
    rt_resilient = settings.risk_tier_resilient_threshold
    rt_observant = settings.risk_tier_observant_threshold
    rt_uncertain  = settings.risk_tier_uncertain_threshold

    def _tier_case(col):
        """SQLAlchemy CASE para clasificar diucp → risk tier en la query."""
        from sqlalchemy import case as sa_case
        return sa_case(
            (col >= float(rt_resilient), "RESILIENT"),
            (col >= float(rt_observant), "OBSERVANT"),
            (col >= float(rt_uncertain), "UNCERTAIN"),
            else_="REQUIRES_TRAINING",
        )

    tier_rows = (await db.execute(
        select(
            _tier_case(SimulationSession.diucp).label("tier"),
            func.count().label("n"),
        )
        .where(SimulationSession.token_id.in_(token_subq))
        .where(SimulationSession.status.in_(_SCORED_STATUSES))
        .where(SimulationSession.diucp.is_not(None))
        .group_by("tier")
    )).all()

    risk_tier_distribution: dict[str, int] = {
        row.tier: row.n for row in tier_rows
    }

    # 7. Promedios globales — AVG en DB → Decimal en Python
    avg_diucp_raw = await db.scalar(
        select(func.avg(SimulationSession.diucp))
        .where(SimulationSession.token_id.in_(token_subq))
        .where(SimulationSession.status.in_(_SCORED_STATUSES))
    )
    avg_diucp = _to_decimal(avg_diucp_raw)

    avg_vd_raw = await db.scalar(
        select(func.avg(cast(SimulationSession.verification_depth, Integer)))
        .where(SimulationSession.token_id.in_(token_subq))
        .where(SimulationSession.status.in_(_SCORED_STATUSES))
    )
    avg_verification_depth = _to_decimal(avg_vd_raw)

    # 8. Brecha de silencio — COUNT en DB
    silence_gap_count = await db.scalar(
        select(func.count())
        .where(SimulationSession.token_id.in_(token_subq))
        .where(SimulationSession.status.in_(_SCORED_STATUSES))
        .where(SimulationSession.silent_system_failure.is_(True))
    ) or 0

    silence_gap_rate = _rate(silence_gap_count, sessions_scored)

    # 9. Desglose por caso — un query con GROUP BY doble
    case_rows = (await db.execute(
        select(
            SimulationSession.case_id,
            SimulationSession.behavioral_profile,
            func.count().label("n"),
            func.avg(SimulationSession.diucp).label("avg_diucp"),
            func.sum(
                cast(SimulationSession.silent_system_failure, Integer)
            ).label("silence_count"),
        )
        .where(SimulationSession.token_id.in_(token_subq))
        .where(SimulationSession.status.in_(_SCORED_STATUSES))
        .group_by(SimulationSession.case_id, SimulationSession.behavioral_profile)
        .order_by(SimulationSession.case_id)
    )).all()

    # Agrupar por case_id en Python (ya vienen los conteos del DB)
    case_map: dict[str, dict] = {}
    for row in case_rows:
        cid = row.case_id
        if cid not in case_map:
            case_map[cid] = {
                "profile_distribution": {},
                "total": 0,
                "avg_diucp_sum": Decimal("0"),
                "avg_diucp_n": 0,
                "silence_count": 0,
            }
        profile_label = row.behavioral_profile.value if row.behavioral_profile else "UNKNOWN"
        case_map[cid]["profile_distribution"][profile_label] = row.n
        case_map[cid]["total"] += row.n
        if row.avg_diucp is not None:
            case_map[cid]["avg_diucp_sum"] += _to_decimal(row.avg_diucp) * row.n
            case_map[cid]["avg_diucp_n"] += row.n
        case_map[cid]["silence_count"] += (row.silence_count or 0)

    case_insights: list[CaseInsight] = []
    for cid, data in case_map.items():
        total = data["total"]
        comprometido = data["profile_distribution"].get(
            BehavioralProfile.COMPROMETIDO.value, 0
        )
        case_avg_diucp = (
            (data["avg_diucp_sum"] / data["avg_diucp_n"]).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            if data["avg_diucp_n"] > 0
            else Decimal("0")
        )
        case_insights.append(CaseInsight(
            case_id=cid,
            sessions_count=total,
            profile_distribution=data["profile_distribution"],
            avg_diucp=str(case_avg_diucp),
            fall_rate=str(_rate(comprometido, total)),
            silence_gap_count=data["silence_count"],
            silence_gap_rate=str(_rate(data["silence_count"], total)),
        ))

    case_insights.sort(key=lambda c: c.fall_rate, reverse=True)

    return InsightsResponse(
        assignment_id=assignment_id,
        assignment_name=assignment.name,
        tokens_issued=tokens_issued,
        tokens_redeemed=tokens_redeemed,
        tokens_completed=tokens_completed,
        sessions_scored=sessions_scored,
        cohort_meets_minimum=True,
        cohort_min_size=cohort_min,
        profile_distribution=profile_distribution,
        risk_tier_distribution=risk_tier_distribution,
        avg_diucp=str(avg_diucp),
        avg_verification_depth=str(avg_verification_depth),
        silence_gap_count=silence_gap_count,
        silence_gap_rate=str(silence_gap_rate),
        case_insights=case_insights,
    )
