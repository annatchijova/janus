"""
GET /api/v1/users/{user_id}/profile

Individual-level behavioral analytics for one participant.

This is the per-user counterpart to GET /companies/{id}/insights:
  companies → cohort-level patterns (organizational)
  users     → individual-level patterns (per participant)

WHAT THIS RETURNS
=================
  total_sessions:                  total number of scored sessions for this user
  avg_diucp:                       mean DIUCP across all scored sessions
  behavioral_consistency:          current consistency (last N sessions, same formula
                                   as POST /sessions Axis 4). None if < 2 sessions.
  risk_tier_distribution:          how many sessions landed in each tier
  behavioral_profile_distribution: how many sessions produced each profile
  diucp_trend:                     chronological DIUCP history (last N_SESSIONS_WINDOW)
                                   for sparkline / progress visualization
  silent_system_failure_rate:      fraction of sessions with no organizational trace

DESIGN DECISIONS
================
- behavioral_consistency here is the CURRENT value (computed from the most recent
  N_SESSIONS_WINDOW sessions). It reflects what would be injected into the next
  session, not the value stored in any specific past session.
- diucp_trend is capped at N_SESSIONS_WINDOW entries (chronological, oldest first).
  Longer history can be obtained via GET /sessions?user_id=... with pagination.
- 404 if the user_id has no scored sessions. This avoids leaking user existence
  for users who have only submitted sessions that didn't reach SCORED status.
- user_id must be a valid UUID. Non-UUID user_ids are 422.
- AISLAMIENTO MULTI-TENANT (obligatorio): la query filtra por
  `SimulationSession.company_id == company.id` (require_org_admin). Sin ese
  filtro, un org_admin podría leer el perfil conductual de un user_id de OTRA
  empresa (IDOR). NO eliminar el filtro de company_id — es control de acceso,
  no solo un detalle de schema.
"""
from __future__ import annotations

import uuid
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.consistency import compute_behavioral_consistency, N_SESSIONS_WINDOW
from ...core.diucp_config import DEFAULT_CONFIG
from ...core.risk_tier import tier_from_diucp
from ...db import get_db
from .clerk_auth import require_org_admin
from ...models.company import Company
from ...models.session import BehavioralProfile, SessionStatus, SimulationSession
from .schemas import DiucpTrendEntry, UserProfileResponse

router = APIRouter(prefix="/users", tags=["users"])


# ---------------------------------------------------------------------------
# Aggregation helpers (pure — no DB)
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


def _iso(dt) -> str:  # type: ignore[type-arg]
    return dt.isoformat() if dt is not None else ""


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.get("/{user_id}/profile", response_model=UserProfileResponse)
async def get_user_profile(
    user_id: str,
    company: Company = Depends(require_org_admin),
    db: AsyncSession = Depends(get_db),
) -> UserProfileResponse:
    """
    Return individual behavioral analytics for one participant.

    404 if the user has no scored sessions.
    422 if user_id is not a valid UUID.

    behavioral_consistency reflects the CURRENT cross-session stability,
    computed from the most recent N_SESSIONS_WINDOW scored sessions —
    the same value that would be injected into the participant's next session.
    """
    # 1. Validate user_id
    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid user_id: '{user_id}'")

    # 2. Load ALL scored sessions for this user (for total_sessions + full distribution)
    all_result = await db.execute(
        select(SimulationSession)
        .where(
            SimulationSession.user_id == uid,
            SimulationSession.company_id == company.id,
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
            detail=f"No scored sessions found for user '{user_id}'.",
        )

    total_sessions = len(all_sessions)

    # 3. Trend window — last N_SESSIONS_WINDOW sessions (chronological: oldest first)
    trend_sessions = all_sessions[-N_SESSIONS_WINDOW:]

    # 4. Behavioral consistency — same formula and window as session creation.
    #    La ventana son las últimas N sesiones CON diucp (el path de creación
    #    filtra diucp IS NOT NULL en SQL antes del LIMIT). Cortar las últimas N
    #    sesiones y recién después descartar diucp NULL (filas legacy COMPLETED)
    #    produciría una ventana más chica → una consistency distinta de la que
    #    se inyecta en la próxima sesión del participante.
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

    # 5. Build trend entries (chronological, oldest first — standard for sparklines)
    diucp_trend = [
        DiucpTrendEntry(
            session_id=str(s.id),
            case_id=s.case_id,
            diucp=str(s.diucp) if s.diucp is not None else "0",
            risk_tier=(
                tier_from_diucp(Decimal(str(s.diucp))).value
                if s.diucp is not None else "REQUIRES_TRAINING"
            ),
            started_at=_iso(s.started_at),
        )
        for s in trend_sessions
        if s.diucp is not None
    ]

    # 6. Aggregate over all sessions
    return UserProfileResponse(
        user_id=user_id,
        total_sessions=total_sessions,
        avg_diucp=_avg_diucp(all_sessions),
        behavioral_consistency=consistency_str,
        risk_tier_distribution=_risk_tier_distribution(all_sessions),
        behavioral_profile_distribution=_profile_distribution(all_sessions),
        diucp_trend=diucp_trend,
        silent_system_failure_rate=_silent_failure_rate(all_sessions),
    )
