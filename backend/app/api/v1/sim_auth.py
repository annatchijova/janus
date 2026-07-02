"""
Simulation auth — token redemption and cookie-based session management.

Flow:
  1. Participant receives link: /sim/start?token=<uuid>
  2. Frontend POSTs to /api/v1/sim/auth with { "token": "<uuid>" }
  3. Server validates token, sets HttpOnly cookie, marks token as redeemed
  4. All subsequent /surface/ and /sim/ requests use the cookie

PRIVACY INVARIANT: The token contains NO identity information.
The cookie value is the token UUID — opaque, unlinkable to any person.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from ...rate_limit import limiter
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...db import get_db
from ...models.assignment import Assignment, AssignmentStatus
from ...models.simulation_token import SimulationToken

router = APIRouter(prefix="/sim", tags=["simulation"])

COOKIE_NAME = "sim_token"
COOKIE_PATH = "/api/v1"


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class SimAuthRequest(BaseModel):
    token: str  # UUID string


class SimAuthResponse(BaseModel):
    status: str          # "ok"
    cases_total: int     # how many cases in the assignment
    cases_completed: int # how many this token has already completed


# ---------------------------------------------------------------------------
# Auth dependency — resolves cookie → SimulationToken
# ---------------------------------------------------------------------------

async def get_sim_token(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> SimulationToken:
    """
    Dependency that extracts and validates the simulation cookie.
    Returns the SimulationToken ORM object or raises 403.

    403 is returned for ALL failure modes — expired, completed, missing,
    invalid UUID, not redeemed. No information leakage about why.
    """
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        raise HTTPException(status_code=403, detail="Forbidden")

    try:
        token_uuid = uuid.UUID(raw)
    except ValueError:
        raise HTTPException(status_code=403, detail="Forbidden")

    result = await db.execute(
        select(SimulationToken).where(SimulationToken.token == token_uuid)
    )
    token = result.scalar_one_or_none()

    if token is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Must have been sent (email delivery succeeded)
    if token.sent_at is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Must be redeemed (cookie was set via /sim/auth)
    if token.redeemed_at is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Must not be expired
    now = datetime.now(timezone.utc)
    if token.expires_at <= now:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Must not be completed
    if token.completed_at is not None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Assignment must be active
    result = await db.execute(
        select(Assignment).where(Assignment.id == token.assignment_id)
    )
    assignment = result.scalar_one_or_none()
    if assignment is None or assignment.status != AssignmentStatus.ACTIVE:
        raise HTTPException(status_code=403, detail="Forbidden")
    if assignment.expires_at <= now:
        raise HTTPException(status_code=403, detail="Forbidden")

    return token


# ---------------------------------------------------------------------------
# POST /api/v1/sim/auth — redeem token, set cookie
# ---------------------------------------------------------------------------

@router.post("/auth", response_model=SimAuthResponse)
@limiter.limit("10/minute")
async def sim_auth(
    request: Request,
    body: SimAuthRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> SimAuthResponse:
    """
    Exchange a simulation token for an HttpOnly cookie.

    The token appears in the URL exactly once (when the participant clicks
    the email link). After redemption, the cookie is the active credential
    and the token in nginx logs is inert.

    Idempotent: calling again with an already-redeemed token returns success
    and refreshes the cookie.
    """
    try:
        token_uuid = uuid.UUID(body.token)
    except ValueError:
        raise HTTPException(status_code=403, detail="Forbidden")

    result = await db.execute(
        select(SimulationToken).where(SimulationToken.token == token_uuid)
    )
    token = result.scalar_one_or_none()
    if token is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Must have been sent (email delivery succeeded) — a token that was never
    # sent cannot be redeemed, even if someone guesses the UUID.
    if token.sent_at is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    now = datetime.now(timezone.utc)

    # Check expiration
    if token.expires_at <= now:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Check assignment is active
    result = await db.execute(
        select(Assignment).where(Assignment.id == token.assignment_id)
    )
    assignment = result.scalar_one_or_none()
    if assignment is None or assignment.status != AssignmentStatus.ACTIVE:
        raise HTTPException(status_code=403, detail="Forbidden")
    if assignment.expires_at <= now:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Check not already completed
    if token.completed_at is not None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Mark as redeemed (idempotent — only set if not already set)
    if token.redeemed_at is None:
        token.redeemed_at = now
        await db.commit()

    # Count completed cases for this token (scored only — not in-progress/abandoned).
    from ...models.session import SimulationSession, SessionStatus
    completed_result = await db.execute(
        select(SimulationSession.case_id).distinct().where(
            SimulationSession.token_id == token.token,
            SimulationSession.status.in_([
                SessionStatus.SCORED,
                SessionStatus.REPORTED,
                SessionStatus.COMPLETED,
            ]),
        )
    )
    completed_case_ids = set(completed_result.scalars().all())
    cases_total = len(assignment.case_ids)
    cases_completed = len(completed_case_ids & set(assignment.case_ids))

    # Set cookie
    is_secure = settings.env != "development"
    max_age = int((token.expires_at - now).total_seconds())
    response.set_cookie(
        key=COOKIE_NAME,
        value=str(token.token),
        httponly=True,
        secure=is_secure,
        samesite="strict",
        path=COOKIE_PATH,
        max_age=max(max_age, 0),
    )

    return SimAuthResponse(
        status="ok",
        cases_total=cases_total,
        cases_completed=cases_completed,
    )


# ---------------------------------------------------------------------------
# GET /api/v1/sim/next — which case should the participant do next?
# ---------------------------------------------------------------------------

class SimNextResponse(BaseModel):
    next_case_id: str | None    # None if all cases completed
    case_index: int             # 1-based position in sequence
    cases_total: int
    cases_completed: int
    is_complete: bool


@router.get("/next", response_model=SimNextResponse)
async def sim_next(
    token: SimulationToken = Depends(get_sim_token),
    db: AsyncSession = Depends(get_db),
) -> SimNextResponse:
    """
    Return the next case_id the participant should complete.
    Cases are completed in the order defined by assignment.case_ids.
    """
    result = await db.execute(
        select(Assignment).where(Assignment.id == token.assignment_id)
    )
    assignment = result.scalar_one_or_none()
    if assignment is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # Find which cases this token has already completed (scored only).
    from ...models.session import SimulationSession, SessionStatus
    completed_result = await db.execute(
        select(SimulationSession.case_id).distinct().where(
            SimulationSession.token_id == token.token,
            SimulationSession.status.in_([
                SessionStatus.SCORED,
                SessionStatus.REPORTED,
                SessionStatus.COMPLETED,
            ]),
        )
    )
    completed_case_ids = set(completed_result.scalars().all())

    cases_total = len(assignment.case_ids)
    cases_completed = len(completed_case_ids & set(assignment.case_ids))

    # Find first incomplete case in sequence
    next_case_id: str | None = None
    case_index = cases_completed + 1
    for cid in assignment.case_ids:
        if cid not in completed_case_ids:
            next_case_id = cid
            case_index = assignment.case_ids.index(cid) + 1
            break

    is_complete = next_case_id is None

    # Note: token.completed_at is set by POST /sim/sessions (single source of truth).
    # sim_next only reads completion state, never writes it.

    return SimNextResponse(
        next_case_id=next_case_id,
        case_index=case_index,
        cases_total=cases_total,
        cases_completed=cases_completed,
        is_complete=is_complete,
    )
