"""
EventAuditLog — forensic record of raw → normalized event mapping.

Stores exactly what the client sent (raw_event_type) alongside what the
normalizer produced (normalized_event_type). This is the audit layer that
makes DIUCP scoring decisions reproducible and defensible:

  "For session X, event index 3 was submitted as 'hover_link' (→ HOVER_LINK),
   contributing to verification_depth level 1."

Without this table, you cannot:
  - Audit DIUCP decisions independently of the API layer
  - Diagnose normalization drift across client versions
  - Reproduce scoring bugs with exact original inputs
  - Defend scoring consistency to third parties (SANS / enterprise)

context_snapshot_hash: SHA-256 of context_graph_raw (sort_keys=True) used
during scoring. Links each event to the exact interpretation context that
determined how it was scored. Enables exact reconstruction of the scoring
context for any event in any session.
"""
import uuid
import enum
from datetime import datetime
from sqlalchemy import String, Integer, DateTime, ForeignKey, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from .base import Base


class NormalizationStatus(str, enum.Enum):
    NORMALIZED  = "normalized"   # RawEventType string → EventType via normalizer
    PASSTHROUGH = "passthrough"  # Canonical EventType string passed directly by client
    DROPPED     = "dropped"      # Unknown type (or nav noise like SCROLL)


class EventAuditLog(Base):
    __tablename__ = "event_audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("simulation_sessions.id"),
        nullable=False,
        index=True,
    )

    # Position in the original client-submitted stream (0-based, including DROPPED)
    event_index: Mapped[int] = mapped_column(Integer, nullable=False)

    # Exactly what the client sent in RawEventIn.raw_type
    raw_event_type: Mapped[str] = mapped_column(String(128), nullable=False)

    # EventType.value after normalization. None when normalization_status=DROPPED.
    normalized_event_type: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # How the raw type was resolved
    normalization_status: Mapped[NormalizationStatus] = mapped_column(
        SAEnum(NormalizationStatus), nullable=False
    )

    # Original payload as submitted by the client (not enriched, not modified)
    payload_json: Mapped[dict] = mapped_column(JSONB, default=dict)

    # Milliseconds from session start as submitted by the client
    offset_ms: Mapped[int] = mapped_column(Integer, nullable=False)

    # SHA-256 of context_graph_raw (sort_keys=True) used during scoring.
    # Enables reconstruction of the exact scoring context for this event.
    context_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # ── Hash chain (tamper-evident) ──────────────────────────────────────────
    # Una cadena por sesión, ordenada por event_index (seq = event_index).
    # Se escribe completa en la misma transacción que la sesión — un solo
    # escritor por cadena, sin concurrencia. Ver core/audit.py.
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # HMAC-SHA256(JANUS_HMAC_KEY, entry_hash) — anclaje keyed opcional (NULL sin clave).
    entry_hmac: Mapped[str | None] = mapped_column(String(64), nullable=True)
