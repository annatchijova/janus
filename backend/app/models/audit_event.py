"""
AuditEvent — immutable append-only log of security-relevant actions.

Design constraints:
- No UPDATE or DELETE on this table. Ever.
- Rows are written synchronously inside the same DB transaction as the action.
  Failure to write the audit row rolls back the whole transaction.
- company_id is nullable: events that happen before a company is provisioned
  (e.g. during the webhook that creates the company) carry company_id=None.
- meta is JSONB — store the minimum context needed to reconstruct intent
  without duplicating the source table.
"""
import uuid
from datetime import datetime
from sqlalchemy import DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from .base import Base


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        # Backstop de concurrencia para el hash chain: dos appenders
        # concurrentes al mismo chain_key no pueden producir el mismo seq.
        UniqueConstraint("chain_key", "seq", name="uq_audit_chain_seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # What happened
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, index=True)

    # Who did it — "webhook" | "org_admin" | "system" | "participant"
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # Clerk user/org id, or system identifier — None for anonymous/webhook
    actor_id: Mapped[str | None] = mapped_column(String(256), nullable=True)

    # Tenant context — None only for events that occur before company exists
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )

    # Affected resource
    resource_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(256), nullable=True)

    # Extra context (name, count, status, etc.)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    # ── Hash chain (tamper-evident) ──────────────────────────────────────────
    # Una cadena por empresa; eventos sin empresa van a la cadena "global".
    # entry_hash = sha256(payload canónico + seq + prev_hash); el primer
    # eslabón ancla en GENESIS_HASH. Ver core/hash_chain.py y core/audit.py.
    chain_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # HMAC-SHA256(JANUS_HMAC_KEY, entry_hash) — anclaje keyed opcional. NULL
    # cuando no hay clave configurada (modo hash-only). Detecta la recomputación
    # completa de la cadena por un atacante con acceso de escritura a la DB.
    entry_hmac: Mapped[str | None] = mapped_column(String(64), nullable=True)
