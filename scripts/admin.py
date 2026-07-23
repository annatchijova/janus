#!/usr/bin/env python3
"""
Janus — Company approval/suspension CLI (herramienta de administración)

La ÚNICA forma de cambiar Company.status. No hay panel web de admin — este
script usa acceso directo a la base (la misma DATABASE_URL que corre el
backend), así que no crea una superficie HTTP privilegiada nueva.

Uso (desde la raíz del repo):

    python3 scripts/admin.py list-pending
    python3 scripts/admin.py status <company_id>
    python3 scripts/admin.py approve <company_id> --yes
    python3 scripts/admin.py reject <company_id> --reason "..." --yes
    python3 scripts/admin.py suspend <company_id> --reason "..." --yes
    python3 scripts/admin.py reactivate <company_id> --yes

Todo comando que modifica algo (approve/reject/suspend/reactivate) es un
DRY RUN por default — imprime qué haría (incluido el mail que mandaría) y
requiere --yes para ejecutar. Un CLI con acceso directo a la DB + envío de
mails no debería dispararse por un id tipeado mal.

Cada acción queda registrada en la cadena de auditoría existente de la
empresa (backend/app/core/audit.py) — no un log aparte.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import select  # noqa: E402
from backend.app.core.audit import audit  # noqa: E402
from backend.app.core.clerk_client import resolve_clerk_email  # noqa: E402
from backend.app.core.notify import notify_company_status  # noqa: E402
from backend.app.db import AsyncSessionLocal  # noqa: E402
from backend.app.models.company import Company  # noqa: E402
from backend.app.models.user import User  # noqa: E402

_VALID_TARGETS = {"active", "suspended", "rejected"}


async def _find_contact(db, company_id: uuid.UUID) -> tuple[str | None, str | None]:
    """First user of the company, ordered by created_at — Janus has no
    'owner' role concept the way Phylo's members table does, so this is
    the closest equivalent of an owner-first fallback.

    Returns (email, clerk_user_id). Janus's User model stores
    clerk_user_id, not an email — this resolves the real address via the
    Clerk Backend API (core/clerk_client.py) on demand, never persisting
    it locally. If that lookup fails (no JANUS_CLERK_SECRET_KEY, network
    error, user deleted in Clerk), email is None and the caller falls
    back to printing clerk_user_id for manual lookup — degrades honestly,
    doesn't silently fake an address.
    """
    result = await db.execute(
        select(User.clerk_user_id)
        .where(User.company_id == company_id)
        .order_by(User.created_at.asc())
        .limit(1)
    )
    row = result.first()
    if row is None:
        return None, None
    clerk_user_id = row[0]
    email = await resolve_clerk_email(clerk_user_id)
    return email, clerk_user_id


async def cmd_list_pending() -> None:
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Company).where(Company.status == "pending").order_by(Company.created_at.asc())
        )
        companies = result.scalars().all()
        if not companies:
            print("No pending companies.")
            return
        print(f"{len(companies)} pending compan{'y' if len(companies) == 1 else 'ies'}:\n")
        for c in companies:
            print(f"  {c.id}  {c.name}  (clerk_org_id={c.clerk_org_id})  signed up {c.created_at}")


async def cmd_status(company_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        company = await db.get(Company, company_id)
        if company is None:
            print(f"Unknown company {company_id}")
            return
        email, clerk_user_id = await _find_contact(db, company_id)
        print(f"company_id:        {company.id}")
        print(f"name:              {company.name}")
        print(f"status:            {company.status}")
        print(f"status_reason:     {company.status_reason or '(none)'}")
        print(f"status_changed_at: {company.status_changed_at or '(never)'}")
        print(f"created_at:        {company.created_at}")
        if email:
            print(f"contact:           {email}")
        elif clerk_user_id:
            print(f"contact:           (email lookup failed — clerk_user_id={clerk_user_id})")
        else:
            print("contact:           (no users found)")


async def _set_status(company_id: uuid.UUID, new_status: str, reason: str | None, yes: bool) -> None:
    assert new_status in _VALID_TARGETS
    async with AsyncSessionLocal() as db:
        company = await db.get(Company, company_id)
        if company is None:
            print(f"Unknown company {company_id} — nothing to do.")
            return

        current = company.status
        email, clerk_user_id = await _find_contact(db, company_id)

        print(f"Company:      {company.name} ({company.id})")
        print(f"Current:      {current}")
        print(f"New status:   {new_status}")
        if reason:
            print(f"Reason:       {reason}")
        if email:
            print(f"Contact:      {email}")
        elif clerk_user_id:
            print(f"Contact:      (email lookup failed — clerk_user_id={clerk_user_id}, notification will be skipped)")
        else:
            print("Contact:      (NO USER FOUND — notification will be skipped)")

        if not yes:
            print("\nDry run — nothing changed. Re-run with --yes to apply.")
            return

        company.status = new_status
        company.status_reason = reason
        company.status_changed_at = datetime.now(timezone.utc)

        event_type = {
            "active": "company.approved" if current == "pending" else "company.reactivated",
            "suspended": "company.suspended",
            "rejected": "company.rejected",
        }[new_status]

        await audit(
            db, event_type, actor_type="admin_cli", actor_id="operator",
            company_id=company.id, resource_type="company", resource_id=str(company.id),
            meta={"from_status": current, "to_status": new_status, "reason": reason},
        )
        await db.commit()

        # Best-effort — resolved via Clerk's Backend API (core/clerk_client.py),
        # never persisted locally. Skips silently (already logged above as
        # "email lookup failed") rather than failing the whole command —
        # the status change itself already committed.
        if email:
            await notify_company_status(email, new_status, reason)

        print(f"\nDone — {company.name} is now '{new_status}'.")


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-pending")

    p_status = sub.add_parser("status")
    p_status.add_argument("company_id")

    p_approve = sub.add_parser("approve")
    p_approve.add_argument("company_id")
    p_approve.add_argument("--yes", action="store_true")

    p_reject = sub.add_parser("reject")
    p_reject.add_argument("company_id")
    p_reject.add_argument("--reason")
    p_reject.add_argument("--yes", action="store_true")

    p_suspend = sub.add_parser("suspend")
    p_suspend.add_argument("company_id")
    p_suspend.add_argument("--reason", required=True)
    p_suspend.add_argument("--yes", action="store_true")

    p_reactivate = sub.add_parser("reactivate")
    p_reactivate.add_argument("company_id")
    p_reactivate.add_argument("--yes", action="store_true")

    return parser.parse_args(argv)


async def main(argv: list[str]) -> int:
    args = _parse_args(argv)

    if args.command == "list-pending":
        await cmd_list_pending()
        return 0

    try:
        company_id = uuid.UUID(args.company_id)
    except (ValueError, AttributeError):
        print(f"Error: invalid company id {args.company_id!r}")
        return 1

    if args.command == "status":
        await cmd_status(company_id)
    elif args.command == "approve":
        await _set_status(company_id, "active", None, args.yes)
    elif args.command == "reject":
        await _set_status(company_id, "rejected", args.reason, args.yes)
    elif args.command == "suspend":
        if not args.reason or not args.reason.strip():
            print('Error: suspend requires --reason "..." — an unreasoned suspension cannot exist')
            return 1
        await _set_status(company_id, "suspended", args.reason, args.yes)
    elif args.command == "reactivate":
        await _set_status(company_id, "active", None, args.yes)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
