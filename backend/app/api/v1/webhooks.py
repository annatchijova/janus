"""
POST /api/v1/webhooks/clerk — Clerk organization & membership events.

Handles automatic provisioning of tenants and users from Clerk events.
Signature verification via svix (the same library Clerk uses internally).

Events handled
==============
  organization.created        → create Company row
  organization.updated        → update Company name / slug
  organizationMembership.created  → create User row (or reactivate if exists)
  organizationMembership.deleted  → deactivate User (is_active=False)

Security
========
  Every request must carry the svix-id, svix-timestamp, svix-signature headers.
  If JANUS_CLERK_WEBHOOK_SECRET is empty the endpoint returns 503 — fail-closed.
  Invalid signatures return 400, not 401 (per Clerk recommendation).

Idempotency
===========
  All handlers are idempotent:
  - organization.created: upsert on clerk_org_id — safe to replay
  - organizationMembership.created: upsert on clerk_user_id — safe to replay
  - organizationMembership.deleted: sets is_active=False — idempotent
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import settings
from ...core.audit import audit
from ...core.notify import notify_operator
from ...db import get_db
from ...models.company import Company
from ...models.user import User
from fastapi import Depends

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


# ---------------------------------------------------------------------------
# Signature verification
# ---------------------------------------------------------------------------

def _verify_svix(
    payload: bytes,
    svix_id: str,
    svix_timestamp: str,
    svix_signature: str,
) -> dict:
    """
    Verify a Clerk webhook payload using svix and return the parsed event dict.
    Raises HTTPException(400) on invalid signature.
    """
    if not settings.clerk_webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook not configured")

    from svix.webhooks import Webhook, WebhookVerificationError  # type: ignore[import]
    wh = Webhook(settings.clerk_webhook_secret)
    try:
        return wh.verify(
            payload,
            {
                "svix-id": svix_id,
                "svix-timestamp": svix_timestamp,
                "svix-signature": svix_signature,
            },
        )
    except WebhookVerificationError:
        raise HTTPException(status_code=400, detail="Invalid webhook signature")


# ---------------------------------------------------------------------------
# Event handlers
# ---------------------------------------------------------------------------

async def _handle_organization_created(data: dict, db: AsyncSession) -> None:
    """
    Provision a new Company from an organization.created event.
    Upserts on clerk_org_id so replays are safe.
    """
    clerk_org_id: str = data["id"]
    name: str = data.get("name", "")
    slug: str = data.get("slug", "") or clerk_org_id  # slug is nullable in Clerk

    existing = await db.scalar(
        select(Company).where(Company.clerk_org_id == clerk_org_id)
    )
    if existing is not None:
        # Idempotent replay — update fields in case they changed
        existing.name = name
        existing.slug = slug
        existing.is_active = True
        await audit(db, "company.updated", actor_type="webhook",
              company_id=existing.id,
              resource_type="company", resource_id=str(existing.id),
              meta={"name": name, "slug": slug, "reason": "replay"})
    else:
        company = Company(
            id=uuid.uuid4(),
            clerk_org_id=clerk_org_id,
            name=name,
            slug=slug,
            is_active=True,
            # Admin approval gate (models/company.py, tools/admin.py) — a
            # brand-new signup lands 'pending', not active. is_active=True
            # above is vestigial; status is what clerk_auth.py and
            # sim_sessions.py actually check.
            status="pending",
        )
        db.add(company)
        await audit(db, "company.provisioned", actor_type="webhook",
              company_id=company.id,
              resource_type="company", resource_id=str(company.id),
              meta={"name": name, "slug": slug, "clerk_org_id": clerk_org_id})
        logger.info("Provisioned company clerk_org_id=%s name=%r", clerk_org_id, name)

        await notify_operator(
            f"New Janus signup pending approval: {name}",
            f"A new company just signed up via Clerk (org \"{name}\").\n\n"
            f"Review and approve:\n"
            f"  python -m tools.admin status {company.id}\n"
            f"  python -m tools.admin approve {company.id} --yes\n\n"
            f"Or see everyone waiting:\n"
            f"  python -m tools.admin list-pending",
        )

    await db.commit()


async def _handle_organization_updated(data: dict, db: AsyncSession) -> None:
    """
    Sync Company name and slug from an organization.updated event.
    No-ops if the Company row doesn't exist yet.
    """
    clerk_org_id: str = data["id"]
    existing = await db.scalar(
        select(Company).where(Company.clerk_org_id == clerk_org_id)
    )
    if existing is None:
        logger.warning(
            "organization.updated for unknown clerk_org_id=%s — skipping", clerk_org_id
        )
        return

    name: str = data.get("name", existing.name)
    slug: str = data.get("slug", existing.slug) or existing.slug
    existing.name = name
    existing.slug = slug
    await audit(db, "company.updated", actor_type="webhook",
          company_id=existing.id,
          resource_type="company", resource_id=str(existing.id),
          meta={"name": name, "slug": slug})
    await db.commit()
    logger.info("Updated company clerk_org_id=%s name=%r slug=%r", clerk_org_id, name, slug)


async def _handle_membership_created(data: dict, db: AsyncSession) -> None:
    """
    Create (or reactivate) a User from an organizationMembership.created event.
    """
    org_data: dict = data.get("organization", {})
    user_data: dict = data.get("public_user_data", {})

    clerk_org_id: str = org_data.get("id", "")
    clerk_user_id: str = user_data.get("user_id", "")

    if not clerk_org_id or not clerk_user_id:
        logger.warning("organizationMembership.created missing org/user id — skipping")
        return

    company = await db.scalar(
        select(Company).where(Company.clerk_org_id == clerk_org_id)
    )
    if company is None:
        logger.warning(
            "organizationMembership.created for unprovisioned org %s — skipping", clerk_org_id
        )
        return

    existing = await db.scalar(
        select(User).where(User.clerk_user_id == clerk_user_id)
    )
    if existing is not None:
        # Reactivate (e.g. user was removed and re-added)
        existing.is_active = True
        existing.company_id = company.id
        await audit(db, "user.reactivated", actor_type="webhook",
              company_id=company.id,
              resource_type="user", resource_id=str(existing.id),
              meta={"clerk_user_id": clerk_user_id})
    else:
        user = User(
            id=uuid.uuid4(),
            clerk_user_id=clerk_user_id,
            company_id=company.id,
            is_active=True,
        )
        db.add(user)
        await audit(db, "user.provisioned", actor_type="webhook",
              company_id=company.id,
              resource_type="user", resource_id=str(user.id),
              meta={"clerk_user_id": clerk_user_id})
        logger.info(
            "Provisioned user clerk_user_id=%s company=%s", clerk_user_id, company.id
        )

    await db.commit()


async def _handle_membership_deleted(data: dict, db: AsyncSession) -> None:
    """
    Deactivate a User on organizationMembership.deleted.
    The user row is retained for audit purposes; is_active=False blocks login.
    """
    user_data: dict = data.get("public_user_data", {})
    clerk_user_id: str = user_data.get("user_id", "")

    if not clerk_user_id:
        logger.warning("organizationMembership.deleted missing user_id — skipping")
        return

    user = await db.scalar(
        select(User).where(User.clerk_user_id == clerk_user_id)
    )
    if user is None:
        return  # Already gone or never provisioned

    user.is_active = False
    await audit(db, "user.deactivated", actor_type="webhook",
          company_id=user.company_id,
          resource_type="user", resource_id=str(user.id),
          meta={"clerk_user_id": clerk_user_id})
    await db.commit()
    logger.info("Deactivated user clerk_user_id=%s", clerk_user_id)


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

_HANDLERS = {
    "organization.created": _handle_organization_created,
    "organization.updated": _handle_organization_updated,
    "organizationMembership.created": _handle_membership_created,
    "organizationMembership.deleted": _handle_membership_deleted,
}


@router.post("/clerk", status_code=200)
async def clerk_webhook(
    request: Request,
    svix_id: str = Header(alias="svix-id"),
    svix_timestamp: str = Header(alias="svix-timestamp"),
    svix_signature: str = Header(alias="svix-signature"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Receive and process Clerk organization/membership events.

    All events are idempotent — safe to replay on failure.
    Unknown event types are acknowledged (200) but not processed.
    """
    payload = await request.body()
    event = _verify_svix(payload, svix_id, svix_timestamp, svix_signature)

    event_type: str = event.get("type", "")
    data: dict = event.get("data", {})

    handler = _HANDLERS.get(event_type)
    if handler is None:
        logger.debug("Unhandled Clerk event type: %s", event_type)
        return {"status": "ignored", "event_type": event_type}

    await handler(data, db)
    return {"status": "ok", "event_type": event_type}
