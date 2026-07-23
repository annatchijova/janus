"""
Operator + customer notifications — email (Resend) and Telegram, both
fetch-only via httpx (already a dependency, no new SDK).

Two audiences, two entry points:
  - notify_operator(subject, text): tells ANNA a new company signed up
    and is sitting in 'pending' (api/v1/webhooks.py's
    _handle_organization_created), or fans out to whichever of email /
    Telegram / both are configured. Every channel fails independently,
    logs, and never raises — this must never surface as an error to a
    real signup (the webhook) or block a real login.
  - notify_company_status(email, status, reason): tells the COMPANY's
    contact their account was approved/suspended/rejected/reactivated
    (tools/admin.py). Soft, generic wording for 'rejected' and
    'suspended' — the internal --reason given to the CLI is shown to the
    company for 'suspended' (so they know what to fix) but never for
    'rejected' (never a harsh verdict to a real person).

Config: Settings (app/config.py, JANUS_-prefixed) — admin_email,
resend_api_key, resend_from, telegram_bot_token, telegram_chat_id.
"""
from __future__ import annotations

import logging

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

_RESEND_URL = "https://api.resend.com/emails"
_TELEGRAM_URL_TMPL = "https://api.telegram.org/bot{token}/sendMessage"


async def _send_resend(to: str, subject: str, text: str, html: str) -> None:
    if not settings.resend_api_key:
        logger.info("[notify] RESEND not configured — %s for %s:\n%s", subject, to, text)
        return
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            _RESEND_URL,
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            json={"from": settings.resend_from, "to": [to], "subject": subject, "text": text, "html": html},
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Resend error {resp.status_code}: {resp.text}")


async def _send_telegram(text: str) -> None:
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        return  # channel not configured — silent no-op, same as email's unset-key path
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            _TELEGRAM_URL_TMPL.format(token=settings.telegram_bot_token),
            json={"chat_id": settings.telegram_chat_id, "text": text, "parse_mode": "HTML"},
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Telegram error {resp.status_code}: {resp.text}")


async def notify_operator(subject: str, text: str) -> None:
    """Email + Telegram to the OPERATOR (settings.admin_email /
    settings.telegram_chat_id) — never raises."""
    to = settings.admin_email
    if to:
        try:
            html = f"<p>{text.replace(chr(10) + chr(10), '</p><p>').replace(chr(10), '<br>')}</p>"
            await _send_resend(to, subject, text, html)
        except Exception as exc:  # noqa: BLE001 — a notification failing must never propagate
            logger.error("[notify] email channel failed: %s", exc)
    else:
        logger.info("[notify] JANUS_ADMIN_EMAIL not set — %s:\n%s", subject, text)

    try:
        await _send_telegram(f"<b>{subject}</b>\n{text}")
    except Exception as exc:  # noqa: BLE001
        logger.error("[notify] telegram channel failed: %s", exc)


# Per-status subject/copy for a company's status change (tools/admin.py).
# 'pending' has no email of its own — that's the silent default state a
# new signup lands in, not a transition anyone triggers.
_STATUS_COPY = {
    "active": (
        "Your Janus account is active",
        lambda reason: "Your Janus account has been approved. You can start running simulations right away.",
    ),
    "suspended": (
        "Your Janus account access has been restricted",
        lambda reason: (
            f"Your Janus account has been suspended{': ' + reason if reason else '.'}\n\n"
            "Reply to this email if you'd like to resolve this — access will be restored "
            "once the issue is addressed."
        ),
    ),
    "rejected": (
        "Update on your Janus account",
        lambda reason: (
            "We're not able to approve your Janus account at this time. "
            "Reply to this email if you have questions."
        ),
    ),
}


async def notify_company_status(email: str, status: str, reason: str | None) -> None:
    """Email the COMPANY's contact of an approve/suspend/reject/reactivate
    decision. 'active' covers both first approval and reactivation after a
    suspension — the copy is identical either way. Never raises."""
    if status not in _STATUS_COPY:
        raise ValueError(f"notify_company_status: unknown status {status!r}")
    subject, body_fn = _STATUS_COPY[status]
    text = body_fn(reason)
    html = f"<p>{text.replace(chr(10) + chr(10), '</p><p>')}</p>"
    try:
        await _send_resend(email, subject, text, html)
    except Exception as exc:  # noqa: BLE001
        logger.error("[notify] company status email failed: %s", exc)
