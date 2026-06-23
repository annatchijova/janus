"""
SimulationSession — one run of one case by one user.
Event — a micro-interaction within a session (hover, click, decision change).

INVARIANT: behavioral_deviation and all scores are Numeric(28,10) in DB,
Decimal in Python. Never float.
"""
import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import String, Integer, DateTime, ForeignKey, func, Text
from sqlalchemy import Numeric, Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship
import enum
from .base import Base


class DecisionPath(str, enum.Enum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"


class SessionStatus(str, enum.Enum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    ABANDONED = "abandoned"


class SimulationSession(Base):
    __tablename__ = "simulation_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False
    )

    # Case reference (JSON file hash — chain of custody)
    case_id: Mapped[str] = mapped_column(String(64), nullable=False)
    case_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[SessionStatus] = mapped_column(
        SAEnum(SessionStatus), default=SessionStatus.IN_PROGRESS
    )
    decision_path: Mapped[DecisionPath | None] = mapped_column(
        SAEnum(DecisionPath), nullable=True
    )

    # Timing (milliseconds, integer — no floats)
    time_to_decision_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decision_changes: Mapped[int] = mapped_column(Integer, default=0)

    # Semiotic analysis results from VIGÍA engine
    vectors_detected: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    caie_fractures: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)

    # Behavioral deviation from user's own baseline — Decimal, not float
    behavioral_deviation: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=28, scale=10), nullable=True
    )

    # Generated report content (cached narrative from LLM)
    report_individual: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    locale: Mapped[str] = mapped_column(String(8), default="es")

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["User"] = relationship("User", back_populates="sessions")  # noqa: F821
    events: Mapped[list["SessionEvent"]] = relationship(
        "SessionEvent", back_populates="session"
    )


class EventType(str, enum.Enum):
    HOVER_LINK = "hover_link"
    HOVER_SENDER = "hover_sender"
    CLICK_LINK = "click_link"
    DECISION_CHANGE = "decision_change"
    DECISION_SUBMIT = "decision_submit"
    VERIFY_EXTERNAL = "verify_external"   # user checked another channel
    SCROLL = "scroll"


class SessionEvent(Base):
    __tablename__ = "session_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("simulation_sessions.id"), nullable=False
    )

    event_type: Mapped[EventType] = mapped_column(SAEnum(EventType), nullable=False)

    # Milliseconds from session start — integer, no float
    offset_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Flexible payload: target element, decision value, etc.
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)

    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    session: Mapped[SimulationSession] = relationship(
        "SimulationSession", back_populates="events"
    )
