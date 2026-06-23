"""
User — an employee inside a Company tenant.
Individual report belongs to the user, NEVER shared with the company.
"""
import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, Boolean, func
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Clerk User ID
    clerk_user_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )

    # Locale — es | en
    locale: Mapped[str] = mapped_column(String(8), default="es")

    # Cognitive profile tags built up over sessions
    # e.g. ["procesamiento_literal", "alta_latencia_decision"]
    # NEVER shared with the company. Belongs to the user.
    cognitive_profile: Mapped[dict] = mapped_column(JSONB, default=dict)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    company: Mapped["Company"] = relationship("Company", back_populates="users")  # noqa: F821
    sessions: Mapped[list["SimulationSession"]] = relationship(  # noqa: F821
        "SimulationSession", back_populates="user"
    )
