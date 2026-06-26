"""
Event normalization pipeline — shared between admin and simulation endpoints.

Converts raw UI events (RawEventIn) into canonical EventRecords with full
audit trail. Three paths per event:
  1. RawEventType string -> normalize() -> EventRecord (NORMALIZED)
  2. Canonical EventType string -> EventRecord directly (PASSTHROUGH)
  3. Unknown string -> DROPPED; counted as invalid

Navigation noise (SCROLL) maps through path 1 -> normalize() returns None -> DROPPED.
SCROLL is not counted as "invalid" since it is a known, intentionally-dropped type.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException

from ..models.session import EventType
from .event_normalizer import (
    RawEvent, RawEventType,
    normalize as _normalize_event,
    NormalizationError,
)
from .scoring import EventRecord


# ---------------------------------------------------------------------------
# Pydantic model for raw event input — imported here to avoid circular deps.
# The actual schema is defined in api.v1.schemas; this module accepts the
# same structural contract via duck typing (any object with .raw_type,
# .offset_ms, .payload attributes).
# ---------------------------------------------------------------------------

class _RawEventLike:
    """Protocol-like: anything with raw_type, offset_ms, payload."""
    raw_type: str
    offset_ms: int
    payload: dict


@dataclass
class AuditEntry:
    """Audit record for one input event (including dropped ones)."""
    event_index: int
    raw_event_type: str
    normalized_event_type: str | None   # None when status=DROPPED
    normalization_status: str           # "normalized" | "passthrough" | "dropped"
    payload: dict
    offset_ms: int


def normalize_events(
    events_in: list,
    strict: bool = False,
) -> tuple[list[EventRecord], int, list[AuditEntry]]:
    """
    Convert API event list to canonical EventRecord list.

    Processes one event at a time (not batch) to support per-event audit logging.

    Returns:
        (canonical_events, invalid_count, audit_entries)
        canonical_events: sorted by offset_ms
        invalid_count: events dropped due to truly unknown raw_type
        audit_entries: one entry per input event (including dropped ones)
    """
    canonical_events: list[EventRecord] = []
    invalid_count = 0
    unknown_types: list[str] = []
    audit_entries: list[AuditEntry] = []

    for i, ev_in in enumerate(events_in):
        # --- Path 1: try RawEventType normalization ---
        try:
            raw_type = RawEventType(ev_in.raw_type)
            raw_event = RawEvent(
                raw_type=raw_type,
                offset_ms=ev_in.offset_ms,
                payload=ev_in.payload,
            )
            try:
                canonical = _normalize_event(raw_event)
            except NormalizationError:
                invalid_count += 1
                unknown_types.append(ev_in.raw_type)
                audit_entries.append(AuditEntry(
                    event_index=i,
                    raw_event_type=ev_in.raw_type,
                    normalized_event_type=None,
                    normalization_status="dropped",
                    payload=ev_in.payload,
                    offset_ms=ev_in.offset_ms,
                ))
                continue

            if canonical is None:
                audit_entries.append(AuditEntry(
                    event_index=i,
                    raw_event_type=ev_in.raw_type,
                    normalized_event_type=None,
                    normalization_status="dropped",
                    payload=ev_in.payload,
                    offset_ms=ev_in.offset_ms,
                ))
            else:
                canonical_events.append(canonical)
                audit_entries.append(AuditEntry(
                    event_index=i,
                    raw_event_type=ev_in.raw_type,
                    normalized_event_type=canonical.event_type.value,
                    normalization_status="normalized",
                    payload=ev_in.payload,
                    offset_ms=ev_in.offset_ms,
                ))
            continue

        except ValueError:
            pass  # not a valid RawEventType -- try Path 2

        # --- Path 2: try canonical EventType passthrough ---
        try:
            event_type = EventType(ev_in.raw_type)
            record = EventRecord(
                event_type=event_type,
                offset_ms=ev_in.offset_ms,
                payload=ev_in.payload,
            )
            canonical_events.append(record)
            audit_entries.append(AuditEntry(
                event_index=i,
                raw_event_type=ev_in.raw_type,
                normalized_event_type=event_type.value,
                normalization_status="passthrough",
                payload=ev_in.payload,
                offset_ms=ev_in.offset_ms,
            ))
            continue
        except ValueError:
            pass  # not a valid EventType either

        # --- Path 3: truly unknown ---
        invalid_count += 1
        unknown_types.append(ev_in.raw_type)
        audit_entries.append(AuditEntry(
            event_index=i,
            raw_event_type=ev_in.raw_type,
            normalized_event_type=None,
            normalization_status="dropped",
            payload=ev_in.payload,
            offset_ms=ev_in.offset_ms,
        ))

    if strict and invalid_count > 0:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unknown event type(s) in strict mode: {unknown_types}. "
                "Set JANUS_EVENT_VALIDATION_MODE=soft to drop unknown events silently."
            ),
        )

    # Sort by offset_ms to preserve temporal order
    canonical_events.sort(key=lambda e: e.offset_ms)
    return canonical_events, invalid_count, audit_entries
