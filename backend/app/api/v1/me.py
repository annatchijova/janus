"""
GET  /api/v1/me/profile  — authenticated user's own behavioral analytics
PATCH /api/v1/me/locale  — update locale preference (es | en)

Auth: Clerk JWT (any authenticated member, not just org:admin).
The user sees only their own data — no company-level aggregates.

Privacy invariant: a user can never read another user's profile through
these endpoints. The clerk_user_id from the JWT is the only lookup key.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.consistency import compute_behavioral_consistency, N_SESSIONS_WINDOW
from ...core.diucp_config import DEFAULT_CONFIG
from ...core.risk_tier import tier_from_diucp
from ...db import get_db
from .clerk_auth import require_clerk_user
from ...models.session import BehavioralProfile, SessionStatus, SimulationSession
from ...models.user import User
from .schemas import DiucpTrendEntry, UserProfileResponse

router = APIRouter(prefix="/me", tags=["me"])

_VALID_LOCALES = {"es", "en"}


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class LocaleUpdateRequest(BaseModel):
    locale: str = Field(..., pattern=r"^(es|en)$")


class LocaleUpdateResponse(BaseModel):
    locale: str


# ---------------------------------------------------------------------------
# Aggregation helpers (shared logic with users.py — no duplication possible
# without a shared module; copied to avoid coupling the two endpoint layers)
# ---------------------------------------------------------------------------

def _avg_diucp(sessions: list[SimulationSession]) -> str:
    values = [Decimal(str(s.diucp)) for s in sessions if s.diucp is not None]
    if not values:
        return "N/A"
    avg = (sum(values) / Decimal(len(values))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    return str(avg)


def _risk_tier_distribution(sessions: list[SimulationSession]) -> dict[str, int]:
    tiers = {"RESILIENT": 0, "OBSERVANT": 0, "UNCERTAIN": 0, "REQUIRES_TRAINING": 0}
    for s in sessions:
        if s.diucp is not None:
            t = tier_from_diucp(Decimal(str(s.diucp))).value
            if t in tiers:
                tiers[t] += 1
    return tiers


def _profile_distribution(sessions: list[SimulationSession]) -> dict[str, int]:
    dist = {p.value: 0 for p in BehavioralProfile}
    for s in sessions:
        if s.behavioral_profile is not None:
            v = s.behavioral_profile.value
            if v in dist:
                dist[v] += 1
    return dist


def _silent_failure_rate(sessions: list[SimulationSession]) -> str:
    if not sessions:
        return "0"
    count = sum(1 for s in sessions if bool(s.silent_system_failure))
    rate = (Decimal(count) / Decimal(len(sessions))).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    return str(rate)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("/profile", response_model=UserProfileResponse)
async def get_my_profile(
    user: User = Depends(require_clerk_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfileResponse:
    """
    Return the authenticated user's own behavioral analytics.

    Returns 404 if the user has no scored sessions yet.
    """
    all_result = await db.execute(
        select(SimulationSession)
        .where(
            SimulationSession.user_id == user.id,
            SimulationSession.status.in_([
                SessionStatus.SCORED,
                SessionStatus.REPORTED,
                SessionStatus.COMPLETED,
            ]),
        )
        .order_by(SimulationSession.started_at.asc(), SimulationSession.id.asc())
    )
    all_sessions: list[SimulationSession] = all_result.scalars().all()

    if not all_sessions:
        raise HTTPException(
            status_code=404,
            detail="No scored sessions found yet.",
        )

    trend_sessions = all_sessions[-N_SESSIONS_WINDOW:]

    # Misma ventana que el path de creación: últimas N sesiones CON diucp
    # (ver nota en users.py — cortar antes de filtrar NULL divergiría).
    scored_sessions = [s for s in all_sessions if s.diucp is not None]
    prior_scores = [
        Decimal(str(s.diucp))
        for s in reversed(scored_sessions[-N_SESSIONS_WINDOW:])
    ]
    raw_consistency = compute_behavioral_consistency(
        prior_scores,
        reference_std=DEFAULT_CONFIG.consistency_reference_std,
    )
    consistency_str: str | None = str(raw_consistency) if raw_consistency is not None else None

    diucp_trend = [
        DiucpTrendEntry(
            session_id=str(s.id),
            case_id=s.case_id,
            diucp=str(s.diucp) if s.diucp is not None else "0",
            risk_tier=(
                tier_from_diucp(Decimal(str(s.diucp))).value
                if s.diucp is not None else "REQUIRES_TRAINING"
            ),
            started_at=s.started_at.isoformat() if s.started_at else "",
        )
        for s in trend_sessions
        if s.diucp is not None
    ]

    return UserProfileResponse(
        user_id=str(user.id),
        total_sessions=len(all_sessions),
        avg_diucp=_avg_diucp(all_sessions),
        behavioral_consistency=consistency_str,
        risk_tier_distribution=_risk_tier_distribution(all_sessions),
        behavioral_profile_distribution=_profile_distribution(all_sessions),
        diucp_trend=diucp_trend,
        silent_system_failure_rate=_silent_failure_rate(all_sessions),
    )


@router.patch("/locale", response_model=LocaleUpdateResponse)
async def update_my_locale(
    body: LocaleUpdateRequest,
    user: User = Depends(require_clerk_user),
    db: AsyncSession = Depends(get_db),
) -> LocaleUpdateResponse:
    """
    Update the authenticated user's locale preference.

    Accepted values: "es", "en".
    """
    user.locale = body.locale
    await db.commit()
    return LocaleUpdateResponse(locale=user.locale)
