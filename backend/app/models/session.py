"""
SimulationSession — one run of one case by one user.
SessionEvent — a micro-interaction within a session.

INVARIANT: DIUCP scores and all behavioral metrics are Numeric(28,10) in DB,
Decimal in Python. Never float.

Event taxonomy covers:
  - Explicit actions (buttons): DECISION_SUBMIT, DECISION_CHANGE
  - Contextual actions (verification): CONTEXT_RETRIEVAL, VERIFY_EXTERNAL,
    INSPECT_HEADERS, OPEN_TICKET
  - Implicit actions (most valuable — not consciously declared): HOVER_*,
    CLICK_LINK, CHANNEL_SWITCH, ABANDON_SESSION, SILENT_CLOSE

Implicit events reveal behavior the participant does not consciously declare.
"""
import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import String, Integer, DateTime, ForeignKey, func, Text, Boolean, CheckConstraint, UniqueConstraint, Index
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
    E = "E"
    F = "F"
    G = "G"
    NONE = "NONE"  # No button pressed — no-button scenarios or abandonment


class SessionStatus(str, enum.Enum):
    # Legacy values (kept for backwards compatibility with existing DB rows)
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    ABANDONED = "abandoned"

    # State machine values (Fase 1 hardening)
    # CREATED   → session_id allocated, request accepted
    # ACTIVE    → events being recorded (future: streaming mode)
    # SUBMITTED → participant submitted final decision
    # SCORED    → DIUCP pipeline complete, DiucpResult stored
    # REPORTED  → GET /report called at least once, narrative generated
    CREATED = "created"
    ACTIVE = "active"
    SUBMITTED = "submitted"
    SCORED = "scored"
    REPORTED = "reported"


class BehavioralProfile(str, enum.Enum):
    COMPROMETIDO = "COMPROMETIDO"
    VERIFICA = "VERIFICA"
    CORRECTO_SILENCIOSO = "CORRECTO_SILENCIOSO"
    SOBRE_REACCION = "SOBRE_REACCION"
    PARALISIS_OPERACIONAL = "PARALISIS_OPERACIONAL"
    ACCION_NO_VERIFICADA = "ACCION_NO_VERIFICADA"
    NO_ACTION_REQUIRED = "NO_ACTION_REQUIRED"


class SimulationSession(Base):
    __tablename__ = "simulation_sessions"
    __table_args__ = (
        # PRIVACY CONSTRAINT: token_id and user_id are mutually exclusive.
        CheckConstraint(
            "(token_id IS NOT NULL AND user_id IS NULL) OR "
            "(token_id IS NULL AND user_id IS NOT NULL) OR "
            "(token_id IS NULL AND user_id IS NULL)",
            name="token_xor_user",
        ),
        # IDEMPOTENCY: one session per token+case (prevents race condition duplicates).
        UniqueConstraint("token_id", "case_id", name="uq_session_token_case"),
        # IDEMPOTENCY: one session per idempotency_key (prevents concurrent duplicate submissions).
        UniqueConstraint("idempotency_key", name="uq_session_idempotency_key"),
        # HOT PATHS (migración d9f6b4a2c7e0): listado admin y ventana de
        # consistency ordenan por (started_at, id) dentro de un tenant/usuario;
        # los compuestos sirven el ORDER BY desde el índice.
        Index("ix_sim_sessions_company_started", "company_id", "started_at", "id"),
        Index("ix_sim_sessions_user_started", "user_id", "started_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # --- Identity: exactly one of these is set (CHECK constraint above) ---

    # Anonymous participant via simulation token (privacy-preserving flow).
    token_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("simulation_tokens.token"), nullable=True
    )
    # Registered user via Clerk JWT (legacy admin flow).
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True, index=True
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id"), nullable=True, index=True
    )

    # Case reference — chain of custody
    case_id: Mapped[str] = mapped_column(String(64), nullable=False)
    case_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[SessionStatus] = mapped_column(
        SAEnum(SessionStatus), default=SessionStatus.IN_PROGRESS
    )
    decision_path: Mapped[DecisionPath] = mapped_column(
        SAEnum(DecisionPath), default=DecisionPath.NONE
    )

    # Why the branch could not be named, or NULL when it was resolved cleanly.
    # Set when two branches describe the session equally well, which is a
    # defect in the case definition rather than a participant behaviour. Such
    # a row is NOT interchangeable with decision_path=NONE: choosing nothing is
    # an observed outcome and stays scorable, while this is an undecidable
    # definition and must be excluded from any rate. See
    # core.branch_resolution for the resolution rules.
    branch_ambiguity: Mapped[str | None] = mapped_column(Text, nullable=True)

    # -----------------------------------------------------------------------
    # Timing (all milliseconds, integer — never float)
    # -----------------------------------------------------------------------
    time_to_first_action_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    time_to_decision_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    decision_changes: Mapped[int] = mapped_column(Integer, default=0)

    # -----------------------------------------------------------------------
    # DIUCP — Decision Integrity Under Contextual Pressure
    # All Decimal / Numeric(28,10) — never float.
    # -----------------------------------------------------------------------

    # Axis 1: Verification Depth (0–4 ordinal)
    # 0=none, 1=hover/superficial, 2=internal, 3=external_async, 4=external_voice
    verification_depth: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Axis 2: Action Safety (0–4 ordinal, higher = more dangerous/irreversible)
    # 0=read, 1=respond, 2=access, 3=credentials/tokens, 4=system_change
    action_safety: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Axis 3: Context Sensitivity (0.00–1.00)
    # Did participant adapt to actual context signals vs. surface pattern?
    context_sensitivity: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=28, scale=10), nullable=True
    )

    # Axis 4: Behavioral Consistency (0.00–1.00, null until >= 2 sessions)
    behavioral_consistency: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=28, scale=10), nullable=True
    )

    # Axis 5: Silent System Failure (bool)
    # True = correct decision, but no report/escalation left in system.
    # Not a penalty for the individual. Surfaces as organizational risk signal only.
    silent_system_failure: Mapped[bool] = mapped_column(Boolean, default=False)

    # Composite DIUCP score (0.00–1.00, higher = greater decision integrity)
    diucp: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=28, scale=10), nullable=True
    )

    # Behavioral profile assigned by scoring engine
    behavioral_profile: Mapped[BehavioralProfile | None] = mapped_column(
        SAEnum(BehavioralProfile), nullable=True
    )

    # -----------------------------------------------------------------------
    # Semiotic analysis (from VIGÍA engine via case context_graph)
    # -----------------------------------------------------------------------
    vectors_detected: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    caie_fractures: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)

    # Deviation from this user's own historical baseline
    behavioral_deviation: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=28, scale=10), nullable=True
    )

    # -----------------------------------------------------------------------
    # Derived telemetry signals (computed from event sequence post-session)
    # -----------------------------------------------------------------------

    # Shannon entropy over event type sequence (bits, stored as Decimal)
    path_entropy: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=28, scale=10), nullable=True
    )

    # Hesitation count: hover → abandon → return on the same element
    hesitation_count: Mapped[int] = mapped_column(Integer, default=0)

    # Number of channel switches during session
    channel_switch_count: Mapped[int] = mapped_column(Integer, default=0)

    # Number of context retrieval actions (CTX button presses)
    context_retrievals: Mapped[int] = mapped_column(Integer, default=0)

    # Whether participant interacted with any decoy button
    decoy_interaction: Mapped[bool] = mapped_column(Boolean, default=False)

    # -----------------------------------------------------------------------
    # Temporal / cognitive load context (from case context_graph)
    # -----------------------------------------------------------------------
    cognitive_load_context: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )  # e.g. "post_lunch_dip", "end_of_week", "incident_active"

    # -----------------------------------------------------------------------
    # Idempotency (Fase 1 hardening)
    # -----------------------------------------------------------------------
    # Client-supplied Idempotency-Key header. If provided and a session with
    # the same key+user_id already exists, the original response is replayed.
    # nullable=True: pre-auth mode; not all clients send this header.
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)

    # -----------------------------------------------------------------------
    # Audit trail (DecisionTrace metadata)
    # -----------------------------------------------------------------------
    trace_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # config_hash: SHA-256 of DiucpConfigV1 canonical blob (weights + thresholds +
    # noise params). Separate audit dimension from trace_hash: trace_hash proves
    # "same events → same score"; config_hash proves "same parameters were in effect".
    # Null on sessions created before Fase 4-A.2 (pre-migration rows).
    config_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    engine_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    trace_version: Mapped[int] = mapped_column(Integer, default=1)

    # -----------------------------------------------------------------------
    # Report
    # -----------------------------------------------------------------------
    locale: Mapped[str] = mapped_column(String(8), default="es")
    report_individual: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    simulation_token: Mapped["SimulationToken"] = relationship(  # noqa: F821
        "SimulationToken", back_populates="sessions"
    )
    user: Mapped["User"] = relationship("User", back_populates="sessions")  # noqa: F821
    events: Mapped[list["SessionEvent"]] = relationship(
        "SessionEvent", back_populates="session"
    )


class EventType(str, enum.Enum):
    # --- Explicit actions (buttons) ---
    DECISION_SUBMIT = "decision_submit"      # final declared decision
    DECISION_CHANGE = "decision_change"      # changed choice before submitting

    # --- Contextual actions (verification, investigation) ---
    CONTEXT_RETRIEVAL = "context_retrieval"  # used a CTX button
    VERIFY_EXTERNAL = "verify_external"      # checked another channel out-of-band
    INSPECT_HEADERS = "inspect_headers"      # explicit technical header inspection
    OPEN_TICKET = "open_ticket"              # opened formal ticket or SOC report

    # --- Implicit actions (most valuable — reveal unconstrained behavior) ---
    HOVER_LINK = "hover_link"                # inspected URL before clicking
    HOVER_SENDER = "hover_sender"            # inspected sender identity
    HOVER_ATTACHMENT = "hover_attachment"    # considered attachment without opening
    CLICK_LINK = "click_link"                # opened a link
    CHANNEL_SWITCH = "channel_switch"        # switched to another comm channel
    ABANDON_SESSION = "abandon_session"      # left without deciding or reporting
    SILENT_CLOSE = "silent_close"            # closed without action or report
    DECOY_INTERACTION = "decoy_interaction"  # interacted with a decoy button

    # --- Attention signals (captured, but not verification) ---
    # Opening the mail and dwelling on its body say when the participant was
    # present, not that they checked a trust signal. They are deliberately
    # absent from scoring._VERIFICATION_EVENTS and _ANY_VERIFICATION, so they
    # are persisted for timing analysis without moving verification_depth.
    EMAIL_OPEN = "email_open"                # opened the message
    HOVER_BODY = "hover_body"                # dwelled on the body text

    # --- Navigation ---
    SCROLL = "scroll"


class SessionEvent(Base):
    __tablename__ = "session_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("simulation_sessions.id"), nullable=False, index=True
    )

    event_type: Mapped[EventType] = mapped_column(SAEnum(EventType), nullable=False)

    # Milliseconds from session start — integer, never float
    offset_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Flexible payload: target element, decision value, channel name, etc.
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)

    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    session: Mapped[SimulationSession] = relationship(
        "SimulationSession", back_populates="events"
    )
