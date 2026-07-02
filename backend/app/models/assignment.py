"""
Assignment — an evaluation batch created by an evaluator.

Contains the list of cases to run and (temporarily) the recipient emails.
recipient_emails is nulled immediately after token distribution — see
POST /api/v1/assignments endpoint for the post-send cleanup logic.

PRIVACY INVARIANT: recipient_emails is the ONLY place where PII
(email addresses) exists. It is nulled post-send. simulation_tokens
NEVER store identity information.
"""
import uuid
import enum
from datetime import datetime

from sqlalchemy import String, Integer, DateTime, Text, ForeignKey, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID, ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class AssignmentStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # Tenant — cada assignment pertenece a una empresa.
    # Nullable en DB para compatibilidad de migración; la app siempre lo setea.
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", name="fk_assignments_company_id"),
        nullable=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(Text, nullable=False)

    # Ordered list of case IDs to run in sequence.
    case_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), nullable=False
    )

    # PII — nulled immediately after sending invitation emails.
    # Before send: list of recipient email addresses.
    # After send: NULL. The evaluator already has this list externally.
    recipient_emails: Mapped[list[str] | None] = mapped_column(
        ARRAY(String(256)), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    status: Mapped[AssignmentStatus] = mapped_column(
        SAEnum(AssignmentStatus), default=AssignmentStatus.ACTIVE, nullable=False
    )

    # Maximum number of tokens that can be generated for this assignment.
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False)

    # Relationship — one assignment has many tokens.
    tokens: Mapped[list["SimulationToken"]] = relationship(  # noqa: F821
        "SimulationToken", back_populates="assignment"
    )
