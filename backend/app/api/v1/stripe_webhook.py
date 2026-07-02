"""
POST /api/v1/webhooks/stripe — Stripe billing events.

Handles subscription lifecycle to keep Company.seats_purchased in sync.

Events handled
==============
  customer.subscription.created  → set seats_purchased from quantity
  customer.subscription.updated  → update seats_purchased from quantity
  customer.subscription.deleted  → set seats_purchased=0

Stripe → Company linkage
========================
  Stripe customer.id is stored in Company.stripe_customer_id.
  This field is populated either:
    a) When Janus creates the Stripe customer (not implemented here — done by
       a separate provisioning step or Stripe Checkout session completion), OR
    b) When the first webhook arrives carrying a new customer.id and the
       Company can be identified by metadata.clerk_org_id (set when creating
       the Stripe customer from Janus).

  If the Company cannot be found for a customer.id, the event is logged and
  acknowledged (200) — Stripe does not retry acknowledged events.

Security
========
  Stripe webhook signature is verified using the Stripe SDK.
  JANUS_STRIPE_WEBHOOK_SECRET must be set to the whsec_... from the dashboard.
  Fail-closed: returns 503 if the secret is not configured.
  Returns 400 on invalid signature (Stripe will retry on 4xx/5xx).

  NOTE: 400 causes Stripe to retry. This is intentional — a bad signature on
  a real event should be retried (clock skew, delivery race). Stripe retries
  up to 72h with exponential backoff.

Idempotency
===========
  All handlers are idempotent. Stripe may deliver the same event multiple
  times; setting seats_purchased to the same value is safe.
"""
from __future__ import annotations

import logging

import stripe
from fastapi import APIRouter, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import Depends

from ...config import settings
from ...core.audit import audit
from ...db import get_db
from ...models.company import Company

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


# ---------------------------------------------------------------------------
# Signature verification
# ---------------------------------------------------------------------------

def _construct_stripe_event(payload: bytes, sig_header: str) -> dict:
    """
    Verify the Stripe webhook signature and return the parsed event dict.
    Raises HTTPException(503) if webhook secret is unconfigured.
    Raises HTTPException(400) on invalid signature (triggers Stripe retry).
    """
    if not settings.stripe_webhook_secret:
        raise HTTPException(status_code=503, detail="Stripe webhook not configured")

    stripe.api_key = settings.stripe_secret_key

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, settings.stripe_webhook_secret
        )
    except stripe.errors.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid Stripe signature")
    except Exception as exc:
        logger.error("stripe.Webhook.construct_event failed: %s", exc)
        raise HTTPException(status_code=400, detail="Malformed Stripe payload")

    return event  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Company lookup helpers
# ---------------------------------------------------------------------------

async def _find_company_by_customer(
    customer_id: str, db: AsyncSession
) -> Company | None:
    """
    Look up Company by stripe_customer_id.
    Returns None if not found — callers decide whether to error or skip.
    """
    return await db.scalar(
        select(Company).where(Company.stripe_customer_id == customer_id)
    )


async def _link_customer_to_company(
    customer_id: str, clerk_org_id: str, db: AsyncSession
) -> Company | None:
    """
    If a Stripe customer carries clerk_org_id in its metadata, link it to the
    matching Company by setting stripe_customer_id. Called once on first event
    for a new customer.
    """
    company = await db.scalar(
        select(Company).where(Company.clerk_org_id == clerk_org_id)
    )
    if company is None:
        return None

    company.stripe_customer_id = customer_id
    # Don't commit here — caller commits after writing audit row
    return company


# ---------------------------------------------------------------------------
# Event handlers
# ---------------------------------------------------------------------------

async def _handle_subscription_upsert(
    subscription: dict, db: AsyncSession, event_type: str
) -> None:
    """
    Sync seats_purchased from a subscription object.
    Called for both .created and .updated events.
    """
    customer_id: str = subscription.get("customer", "")
    if not customer_id:
        logger.warning("%s: missing customer id — skipping", event_type)
        return

    # Total quantity across all items in the subscription
    items: list[dict] = subscription.get("items", {}).get("data", [])
    seats = sum(int(item.get("quantity", 0)) for item in items)

    company = await _find_company_by_customer(customer_id, db)

    # First-time linkage: if company.stripe_customer_id is not set yet,
    # check Stripe customer metadata for clerk_org_id
    if company is None:
        meta: dict = subscription.get("metadata") or {}
        clerk_org_id: str = meta.get("clerk_org_id", "")
        if clerk_org_id:
            company = await _link_customer_to_company(customer_id, clerk_org_id, db)

    if company is None:
        logger.warning(
            "%s: no Company found for stripe_customer_id=%s — skipping",
            event_type, customer_id,
        )
        return

    company.seats_purchased = seats
    await audit(db, f"billing.{event_type}", actor_type="stripe",
          actor_id=customer_id,
          company_id=company.id,
          resource_type="subscription", resource_id=subscription.get("id"),
          meta={"seats_purchased": seats, "status": subscription.get("status")})
    await db.commit()
    logger.info(
        "%s: company=%s seats_purchased=%d", event_type, company.id, seats
    )


async def _handle_subscription_deleted(
    subscription: dict, db: AsyncSession
) -> None:
    """
    On cancellation set seats_purchased=0.
    The company remains active — admin must manually deactivate if needed.
    """
    customer_id: str = subscription.get("customer", "")
    if not customer_id:
        return

    company = await _find_company_by_customer(customer_id, db)
    if company is None:
        logger.warning(
            "customer.subscription.deleted: no Company for customer=%s — skipping",
            customer_id,
        )
        return

    # Capturar el valor ANTES de ponerlo en 0 — si no, el audit registra
    # siempre previous_seats=0 y se pierde cuántos asientos se cancelaron.
    previous_seats = company.seats_purchased
    company.seats_purchased = 0
    await audit(db, "billing.subscription.deleted", actor_type="stripe",
          actor_id=customer_id,
          company_id=company.id,
          resource_type="subscription", resource_id=subscription.get("id"),
          meta={"previous_seats": previous_seats})
    await db.commit()
    logger.info("Subscription cancelled: company=%s seats_purchased set to 0", company.id)


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.post("/stripe", status_code=200)
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(alias="stripe-signature"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """
    Receive and process Stripe billing events.

    All events are idempotent — safe to replay.
    Unknown event types are acknowledged (200) and ignored.
    """
    payload = await request.body()
    event = _construct_stripe_event(payload, stripe_signature)

    event_type: str = event.get("type", "")
    data: dict = event.get("data", {}).get("object", {})

    if event_type in ("customer.subscription.created", "customer.subscription.updated"):
        await _handle_subscription_upsert(data, db, event_type)
    elif event_type == "customer.subscription.deleted":
        await _handle_subscription_deleted(data, db)
    else:
        logger.debug("Unhandled Stripe event: %s", event_type)

    return {"status": "ok", "event_type": event_type}
