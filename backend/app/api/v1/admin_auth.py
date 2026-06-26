"""
Interim admin auth — a single shared-secret guard for forensic read endpoints.

Until a full identity provider (Clerk JWT) is wired, all admin/forensic reads
are protected by one shared secret presented as:

    Authorization: Bearer <JANUS_ADMIN_API_KEY>

Fail-closed: if JANUS_ADMIN_API_KEY is unset, every request is rejected, so a
misconfigured deployment exposes nothing rather than everything.

This intentionally does NOT identify *which* admin is calling — it only proves
the caller holds the deployment secret. Per-user admin identity and
participant self-service reads are deferred to a later phase.
"""
from __future__ import annotations

import hmac

from fastapi import Header, HTTPException

from ...config import settings

_BEARER_PREFIX = "Bearer "


def require_admin(authorization: str | None = Header(default=None)) -> None:
    """
    FastAPI dependency: authorize a forensic/admin read.

    - 403 if the admin secret is not configured (fail-closed).
    - 401 if the Authorization header is missing or not a Bearer token.
    - 403 if the presented token does not match (constant-time compare).
    """
    expected = settings.admin_api_key
    if not expected:
        # Not configured → no one is authorized.
        raise HTTPException(status_code=403, detail="Forbidden")

    if not authorization or not authorization.startswith(_BEARER_PREFIX):
        raise HTTPException(status_code=401, detail="Unauthorized")

    provided = authorization[len(_BEARER_PREFIX):]
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="Forbidden")
