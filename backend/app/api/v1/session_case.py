"""Resolve historical sessions to the exact case definition they used."""

from fastapi import HTTPException

from ...config import settings
from ...core.case_adapter import (
    CaseIntegrityError,
    CaseVersionUnavailable,
    JanusCase,
    load_case_for_session,
)
from ...models.session import SimulationSession


def resolve_session_case(session: SimulationSession, current_case: JanusCase) -> JanusCase:
    """Fail visibly if the stored case hash has no validated definition."""
    try:
        return load_case_for_session(
            current_case, session.case_hash or "", settings.cases_dir,
        )
    except (CaseIntegrityError, CaseVersionUnavailable) as exc:
        raise HTTPException(
            status_code=409,
            detail="The exact case version for this session is unavailable or invalid.",
        ) from exc
