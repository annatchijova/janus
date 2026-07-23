"""
Company — a tenant. Maps 1:1 to a Clerk Organization.
Billing is per active user (seat-based).
"""
import uuid
from datetime import datetime
from sqlalchemy import String, Integer, DateTime, Boolean, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Clerk Organization ID — used to verify tokens
    clerk_org_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)

    name: Mapped[str] = mapped_column(String(256), nullable=False)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)

    # Stripe integration
    stripe_customer_id: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True
    )

    # Seat-based billing
    seats_purchased: Mapped[int] = mapped_column(Integer, default=0)
    seats_active: Mapped[int] = mapped_column(Integer, default=0)

    # Locale preference (overridable per user)
    default_locale: Mapped[str] = mapped_column(String(8), default="es")

    # Vestigial — superseded by `status` below as the source of truth for
    # gating (clerk_auth.py). Kept, not dropped: "nothing is deleted" is
    # this codebase's own discipline (see User.is_active).
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Admin approval/suspension gate (app/core/notify.py, tools/admin.py).
    # New signups from the Clerk organization.created webhook land
    # 'pending' — no dashboard access, no simulation-taking by this
    # company's employees — until an operator runs
    # `python -m tools.admin approve <company_id> --yes`. There is
    # deliberately no web-facing admin panel that can flip this.
    status: Mapped[str] = mapped_column(String(20), default="pending")
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    users: Mapped[list["User"]] = relationship("User", back_populates="company")  # noqa: F821
