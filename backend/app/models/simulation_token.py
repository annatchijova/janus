"""
SimulationToken — opaque access token for a participant in an assignment.

PRIVACY INVARIANT: This table NEVER stores email, user_id, name, or any
other personally identifiable information. The token IS the identity within
the system. The mapping token↔person exists only outside the system
(in the email the participant received) and is never persisted.

Lifecycle:
  1. Created: token generated, sent_at=NULL
  2. Sent:    sent_at set after email delivery succeeds
  3. Failed:  failed_at set if email delivery fails
  4. Redeemed: redeemed_at set when participant exchanges token for cookie
               (token is inert after this — appearing in nginx logs is harmless)
  5. Active:  first_used_at set when first SimulationSession is created
  6. Done:    completed_at set when all cases in assignment are finished
"""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class SimulationToken(Base):
    __tablename__ = "simulation_tokens"

    token: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    assignment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("assignments.id"), nullable=False
    )

    # --- Delivery lifecycle ---
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # --- Usage lifecycle ---

    # Token exchanged for HttpOnly cookie. After this, the token value
    # in nginx access logs is useless — the cookie is the active credential.
    redeemed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # First SimulationSession created with this token.
    # Distinct from redeemed_at: participant may open the link hours before
    # starting the first case.
    first_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # All cases in the assignment completed by this participant.
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Hard expiration for this specific token.
    # Must be <= assignment.expires_at (enforced at application layer,
    # not DB constraint — assignment.expires_at is the ceiling).
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    # --- Relationships ---
    assignment: Mapped["Assignment"] = relationship(  # noqa: F821
        "Assignment", back_populates="tokens"
    )
    sessions: Mapped[list["SimulationSession"]] = relationship(  # noqa: F821
        "SimulationSession", back_populates="simulation_token"
    )
