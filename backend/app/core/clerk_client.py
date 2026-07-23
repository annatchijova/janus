"""
Clerk Backend API client — minimal, single-purpose: resolve a
clerk_user_id to that user's primary email address.

Why this exists: Janus's own User model deliberately never mirrors email
locally (models/user.py — same "never shared" privacy discipline as
individual report data). scripts/admin.py needs a real address to notify
a company's contact on approve/reject/suspend/reactivate
(core/notify.py's notify_company_status) — this is the one place that
address gets resolved, on demand, never persisted.

Auth: Authorization: Bearer <JANUS_CLERK_SECRET_KEY> (settings.clerk_secret_key
— already declared in config.py for this purpose, unused until now).
Fetch-only via httpx, matching the rest of the codebase's philosophy.
"""
from __future__ import annotations

import logging

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

_CLERK_API_BASE = "https://api.clerk.com/v1"


async def resolve_clerk_email(clerk_user_id: str) -> str | None:
    """
    Returns the user's primary email address, or None if it can't be
    resolved (no secret key configured, user not found, network error,
    unexpected response shape). Never raises — a failed lookup degrades
    to "no email available", handled by the caller (scripts/admin.py
    falls back to printing the clerk_user_id for manual lookup).
    """
    if not settings.clerk_secret_key:
        logger.warning("JANUS_CLERK_SECRET_KEY not set — cannot resolve %s to an email", clerk_user_id)
        return None

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{_CLERK_API_BASE}/users/{clerk_user_id}",
                headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
            )
        if resp.status_code == 404:
            logger.warning("Clerk user %s not found (deleted?)", clerk_user_id)
            return None
        if resp.status_code >= 400:
            logger.error("Clerk API error %s resolving %s: %s", resp.status_code, clerk_user_id, resp.text)
            return None

        data = resp.json()
        emails = data.get("email_addresses") or []
        if not emails:
            return None

        primary_id = data.get("primary_email_address_id")
        for e in emails:
            if e.get("id") == primary_id:
                return e.get("email_address")
        # No primary flagged (unusual) — fall back to the first address
        # rather than returning nothing when one clearly exists.
        return emails[0].get("email_address")
    except Exception as exc:  # noqa: BLE001 — a failed lookup degrades, never crashes the CLI
        logger.error("Clerk email lookup failed for %s: %s", clerk_user_id, exc)
        return None
