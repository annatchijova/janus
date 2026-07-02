"""
GET /api/v1/companies/{company_id}/insights

Aggregated behavioral intelligence for one company's simulation cohort.

Architecture:
  Layer 4 output (DiucpResult per session) → aggregated here → structured insights.

No LLM. No text generation (except primary_gap_* which uses the controlled
vocabulary from the explanation layer, not free text).

Cohort validity: at minimum settings.cohort_min_size sessions are required
for statistically meaningful distributions. Below that threshold, cohort_valid=False
is set in the response but fields are still populated.

Performance note: aggregation is done in Python over fetched session rows.
For large cohorts (> 10K sessions), add SQL GROUP BY queries here.
"""
from __future__ import annotations

import uuid
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.risk_tier import tier_from_diucp
from ...db import get_db
from .clerk_auth import require_org_admin
from ...models.company import Company
from ...models.session import BehavioralProfile, SessionStatus, SimulationSession
from .schemas import OrgInsightsResponse

router = APIRouter(prefix="/companies", tags=["companies"])


# ---------------------------------------------------------------------------
# Process gap vocabulary (controlled — no LLM, no free text)
# ---------------------------------------------------------------------------

_GAP_EXTERNAL_VERIFICATION_ES = (
    "Verificación externa disponible no utilizada antes de la decisión."
)
_GAP_EXTERNAL_VERIFICATION_EN = (
    "Available external verification not used before the decision."
)

_GAP_NO_TICKET_ES = (
    "Sin apertura de ticket ni escalamiento al equipo de seguridad."
)
_GAP_NO_TICKET_EN = (
    "No ticket opened and no escalation to the security team."
)

_GAP_NONE_ES = "Sin gaps de proceso identificados en este período."
_GAP_NONE_EN = "No process gaps identified for this period."


# ---------------------------------------------------------------------------
# Internal — aggregation helpers
# ---------------------------------------------------------------------------

def _risk_tier_value(diucp: Decimal) -> str:
    return tier_from_diucp(diucp).value


def _compute_distribution_risk_tier(
    sessions: list[SimulationSession],
) -> dict[str, int]:
    tiers = {"RESILIENT": 0, "OBSERVANT": 0, "UNCERTAIN": 0, "REQUIRES_TRAINING": 0}
    for s in sessions:
        if s.diucp is not None:
            t = _risk_tier_value(Decimal(str(s.diucp)))
            if t in tiers:
                tiers[t] += 1
    return tiers


def _compute_profile_matrix(
    sessions: list[SimulationSession],
) -> dict[str, int]:
    matrix = {p.value: 0 for p in BehavioralProfile}
    for s in sessions:
        if s.behavioral_profile is not None:
            v = s.behavioral_profile.value
            if v in matrix:
                matrix[v] += 1
    return matrix


def _compute_silent_failure_rate(sessions: list[SimulationSession]) -> str:
    if not sessions:
        return "0"
    count = sum(1 for s in sessions if bool(s.silent_system_failure))
    rate = (Decimal(count) / Decimal(len(sessions))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    return str(rate)


def _compute_verification_histogram(sessions: list[SimulationSession]) -> list[int]:
    hist = [0, 0, 0, 0, 0]
    for s in sessions:
        d = s.verification_depth
        if d is not None and 0 <= d <= 4:
            hist[d] += 1
    return hist


def _compute_action_safety_curve(sessions: list[SimulationSession]) -> list[int]:
    curve = [0, 0, 0, 0, 0]
    for s in sessions:
        a = s.action_safety
        if a is not None and 0 <= a <= 4:
            curve[a] += 1
    return curve


def _compute_avg_diucp(sessions: list[SimulationSession]) -> str:
    values = [Decimal(str(s.diucp)) for s in sessions if s.diucp is not None]
    if not values:
        return "N/A"
    avg = (sum(values) / Decimal(len(values))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    return str(avg)


def _compute_primary_gap(sessions: list[SimulationSession]) -> tuple[str, str]:
    """
    Identify the most common process gap across the cohort.
    Derived from stored silent_system_failure and verification_depth fields.
    Returns (gap_es, gap_en).
    """
    if not sessions:
        return _GAP_NONE_ES, _GAP_NONE_EN

    # Gap 1: silent_system_failure — correct decision but no organizational trace
    silent_failures = sum(1 for s in sessions if bool(s.silent_system_failure))

    # Gap 2: low verification depth (0 or 1) despite being scored as safe
    low_verification = sum(
        1 for s in sessions
        if (s.verification_depth is not None and s.verification_depth <= 1)
        and s.behavioral_profile != BehavioralProfile.COMPROMETIDO
        and not bool(s.silent_system_failure)
    )

    if silent_failures >= low_verification and silent_failures > 0:
        return _GAP_NO_TICKET_ES, _GAP_NO_TICKET_EN
    if low_verification > 0:
        return _GAP_EXTERNAL_VERIFICATION_ES, _GAP_EXTERNAL_VERIFICATION_EN
    return _GAP_NONE_ES, _GAP_NONE_EN


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.get("/{company_id}/insights", response_model=OrgInsightsResponse)
async def get_company_insights(
    company_id: str,
    caller: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> OrgInsightsResponse:
    """
    Return aggregated behavioral intelligence for a company's session cohort.

    Requires Clerk JWT with org:admin role. The caller can only access
    insights for their own company — IDOR prevention via company_id check.
    """
    # 1. Parse company_id
    try:
        company_uuid = uuid.UUID(company_id)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid company_id: '{company_id}'")

    # IDOR guard — the caller can only access their own company
    if company_uuid != caller.id:
        raise HTTPException(status_code=403, detail="Forbidden")

    # 2. Load all scored/reported sessions for this company
    result = await db.execute(
        select(SimulationSession)
        .where(SimulationSession.company_id == company_uuid)
        .where(
            SimulationSession.status.in_([
                SessionStatus.SCORED,
                SessionStatus.REPORTED,
                SessionStatus.COMPLETED,   # legacy
            ])
        )
    )
    sessions: list[SimulationSession] = result.scalars().all()

    session_count = len(sessions)
    cohort_valid = session_count >= settings.cohort_min_size

    # 3. Aggregate metrics
    distribution_risk_tier = _compute_distribution_risk_tier(sessions)
    behavioral_profile_matrix = _compute_profile_matrix(sessions)
    silent_system_failure_rate = _compute_silent_failure_rate(sessions)
    verification_depth_histogram = _compute_verification_histogram(sessions)
    action_safety_risk_curve = _compute_action_safety_curve(sessions)
    avg_diucp = _compute_avg_diucp(sessions)
    primary_gap_es, primary_gap_en = _compute_primary_gap(sessions)

    return OrgInsightsResponse(
        company_id=company_id,
        session_count=session_count,
        cohort_valid=cohort_valid,
        avg_diucp=avg_diucp,
        distribution_risk_tier=distribution_risk_tier,
        behavioral_profile_matrix=behavioral_profile_matrix,
        silent_system_failure_rate=silent_system_failure_rate,
        verification_depth_histogram=verification_depth_histogram,
        action_safety_risk_curve=action_safety_risk_curve,
        primary_gap_es=primary_gap_es,
        primary_gap_en=primary_gap_en,
    )
