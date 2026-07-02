"""
Audit event writer — synchronous, inside-transaction.

Usage:
    from ..core.audit import audit
    audit(db, "assignment.created", actor_type="org_admin",
          actor_id=company.clerk_org_id, company_id=company.id,
          resource_type="assignment", resource_id=str(assignment.id),
          meta={"name": assignment.name})
    await db.commit()   # commit includes the audit row

The caller must commit (or the event rolls back with the action — intentional).
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..models.audit_event import AuditEvent


def audit(
    db: AsyncSession,
    event_type: str,
    *,
    actor_type: str,
    actor_id: str | None = None,
    company_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    meta: dict[str, Any] | None = None,
) -> None:
    """
    Add an AuditEvent to the current session.

    Does NOT commit — the caller owns the transaction boundary.
    The event is rolled back if the enclosing transaction fails.
    """
    db.add(
        AuditEvent(
            id=uuid.uuid4(),
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            company_id=company_id,
            resource_type=resource_type,
            resource_id=resource_id,
            meta=meta or {},
        )
    )
