"""
GET /api/v1/surface/{case_id} — restricted simulation surface.

Returns ONLY what the participant needs to see:
  - email (subject, body, from_display, from_address, role)
  - buttons (primary, context, decoy — labels only)
  - channel

Does NOT return:
  - category (MALICIOSO/BENIGNO/AMBIGUO)
  - difficulty
  - decision_tree (behavioral profiles, action_safety scores)
  - context_graph (semiotic analysis metadata)
  - peirce_chain
  - validation block
  - sha256 / hashes

PRIVACY INVARIANT: The participant cannot learn from this endpoint
whether a case is malicious, benign, or ambiguous. All cases look
identical in structure — only content differs.

Auth: cookie-based via get_sim_token dependency.
403 for all unauthorized access (does not reveal case existence).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.case_adapter import JanusCase, load_cases_dir
from ...db import get_db
from ...models.assignment import Assignment
from ...models.session import SimulationSession
from ...models.simulation_token import SimulationToken
from .sim_auth import get_sim_token

router = APIRouter(prefix="/surface", tags=["simulation"])


# ---------------------------------------------------------------------------
# Schemas — minimal surface, no forensic metadata
# ---------------------------------------------------------------------------

class LocalizedStr(BaseModel):
    es: str
    en: str


class SurfaceButton(BaseModel):
    code: str
    label: LocalizedStr


class SurfaceContextButton(BaseModel):
    code: str
    label: LocalizedStr
    reveals: LocalizedStr | None = None


class SurfaceButtonSet(BaseModel):
    primary: list[SurfaceButton]
    context: list[SurfaceContextButton]
    decoy: list[SurfaceButton]


class SurfaceEmail(BaseModel):
    subject: LocalizedStr
    body: LocalizedStr
    from_display: str
    from_address: LocalizedStr
    role: LocalizedStr


class SurfaceResponse(BaseModel):
    """
    What the participant sees. Nothing more.
    No category, no difficulty, no hashes, no decision_tree, no context_graph.
    """
    case_id: str
    channel: str
    email: SurfaceEmail
    buttons: SurfaceButtonSet
    # Which case number is this in the sequence (1-based, for progress display)
    case_index: int
    cases_total: int


# ---------------------------------------------------------------------------
# Dependency — case registry (reuses the same pattern as cases.py)
# ---------------------------------------------------------------------------

def get_cases() -> dict[str, JanusCase]:
    cases_dir = Path(settings.cases_dir)
    if not cases_dir.exists():
        return {}
    return load_cases_dir(cases_dir)


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.get("/{case_id}", response_model=SurfaceResponse)
async def get_surface(
    case_id: str,
    token: SimulationToken = Depends(get_sim_token),
    cases: dict[str, JanusCase] = Depends(get_cases),
    db: AsyncSession = Depends(get_db),
) -> SurfaceResponse:
    """
    Return the restricted simulation surface for one case.

    Validates:
    1. Token is valid (via get_sim_token dependency)
    2. case_id belongs to this token's assignment
    3. Case file exists and is loadable

    Returns 403 for ALL unauthorized access — does not reveal whether
    the case_id exists in the system.
    """
    # 1. Resolve assignment
    result = await db.execute(
        select(Assignment).where(Assignment.id == token.assignment_id)
    )
    assignment = result.scalar_one_or_none()
    if assignment is None:
        raise HTTPException(status_code=403, detail="Forbidden")

    # 2. Verify case_id belongs to this assignment
    #    Returns 403 regardless of whether the case exists — no info leak.
    if case_id not in assignment.case_ids:
        raise HTTPException(status_code=403, detail="Forbidden")

    # 3. Load case
    case = cases.get(case_id)
    if case is None:
        # Case is in assignment but file not found — server-side issue, not auth.
        # Still 403 to participant (no info leak), but this should be logged.
        raise HTTPException(status_code=403, detail="Forbidden")

    # 4. Determine case position in sequence
    case_index = assignment.case_ids.index(case_id) + 1  # 1-based
    cases_total = len(assignment.case_ids)

    # 5. Build surface — ONLY display data, no forensic metadata
    email = SurfaceEmail(
        subject=LocalizedStr(es=case.email.subject.es, en=case.email.subject.en),
        body=LocalizedStr(es=case.email.body.es, en=case.email.body.en),
        from_display=case.email.from_display,
        from_address=LocalizedStr(
            es=case.email.from_address.es,
            en=case.email.from_address.en,
        ),
        role=LocalizedStr(es=case.email.role.es, en=case.email.role.en),
    )

    buttons = SurfaceButtonSet(
        primary=[
            SurfaceButton(
                code=b.code,
                label=LocalizedStr(es=b.label.es, en=b.label.en),
            )
            for b in case.button_set.primary
        ],
        context=[
            SurfaceContextButton(
                code=b.code,
                label=LocalizedStr(es=b.label.es, en=b.label.en),
                reveals=LocalizedStr(es=b.reveals.es, en=b.reveals.en)
                if b.reveals else None,
            )
            for b in case.button_set.context
        ],
        decoy=[
            SurfaceButton(
                code=b.code,
                label=LocalizedStr(es=b.label.es, en=b.label.en),
            )
            for b in case.button_set.decoy
        ],
    )

    channel = case.context_graph_raw.get("channel", {}).get("type", "email")

    return SurfaceResponse(
        case_id=case_id,
        channel=channel,
        email=email,
        buttons=buttons,
        case_index=case_index,
        cases_total=cases_total,
    )
