"""
Event Normalization Layer — separates UI telemetry from scoring semantics.

Two distinct levels:

  RawEvent  (telemetry)   — what the frontend sends. UI-specific.
                            Unstable: changes when the UI changes.
                            Never reaches the scoring engine directly.

  EventRecord (canonical) — what the scoring engine sees. Semantically stable.
                            The mapping from RawEvent → EventRecord is the
                            only place that must be updated when the UI changes.

This separation is what allows:
  - UI rewrites without scoring engine changes
  - New interaction paradigms (mobile, CLI, email) mapping to the same canonical layer
  - Deterministic replay: raw events are stored, normalization is re-applied on replay

RawEventType names are frontend contract strings (snake_case, UI vocabulary).
EventType names are canonical semantic labels (stable, Janus-internal).

Normalization rules:
  - BUTTON_CLICK is disambiguated via payload["button_category"]:
      "primary"  → DECISION_CHANGE  (pre-submit staging)
      "context"  → CONTEXT_RETRIEVAL
      "decoy"    → DECOY_INTERACTION
  - VERIFY_EXTERNAL with payload["voice"] = true → keeps voice flag in CanonicalEvent
  - Events with no known mapping raise NormalizationError (fail loud)
  - Events explicitly mapped to None are DROPPED (navigation noise, not scored)

Axis contribution table (for documentation — authoritative source is scoring.py):

  Raw → Canonical              Verification Level  Axis
  ─────────────────────────────────────────────────────────────────────────────
  link_hover → HOVER_LINK               1         verification_depth
  sender_hover → HOVER_SENDER           1         verification_depth
  attachment_hover → HOVER_ATTACHMENT   1         verification_depth
  header_inspect → INSPECT_HEADERS      2         verification_depth
  button_click[context] → CONTEXT_RETRIEVAL 2     verification_depth
  ticket_open → OPEN_TICKET             2         verification_depth, audit
  channel_switch → CHANNEL_SWITCH       3         verification_depth
  verify_external → VERIFY_EXTERNAL     3/4       verification_depth
  link_click → CLICK_LINK               —         action_safety (heuristic)
  form_submit → DECISION_SUBMIT         —         decision (terminal)
  decision_change → DECISION_CHANGE     —         decision_changes count
  button_click[decoy] → DECOY_INTERACTION —       decoy_interaction
  scroll → SCROLL                       —         DROPPED (navigation)
  session_abandon → ABANDON_SESSION     —         terminal (no decision)
  session_close_silent → SILENT_CLOSE   —         silent_system_failure
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..models.session import EventType
from .schema_version import EVENT_SCHEMA_VERSION


# ---------------------------------------------------------------------------
# RawEventType — UI contract
# ---------------------------------------------------------------------------

class RawEventType(str, Enum):
    """
    Event types as emitted by the frontend.
    These are UI-vocabulary strings. They change when the UI changes.
    The normalizer maps them to stable EventType values.
    """
    LINK_HOVER           = "link_hover"
    SENDER_HOVER         = "sender_hover"
    ATTACHMENT_HOVER     = "attachment_hover"
    HEADER_INSPECT       = "header_inspect"
    LINK_CLICK           = "link_click"
    BUTTON_CLICK         = "button_click"       # disambiguated by payload
    CHANNEL_SWITCH       = "channel_switch"
    VERIFY_EXTERNAL      = "verify_external"
    TICKET_OPEN          = "ticket_open"
    FORM_SUBMIT          = "form_submit"
    DECISION_CHANGE      = "decision_change"
    EMAIL_OPEN           = "email_open"
    HOVER_BODY           = "hover_body"
    SCROLL               = "scroll"
    SESSION_ABANDON      = "session_abandon"
    SESSION_CLOSE_SILENT = "session_close_silent"


# ---------------------------------------------------------------------------
# RawEvent — what the frontend sends
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RawEvent:
    """
    A single UI-level event as emitted by the frontend.

    schema_version: Must match EVENT_SCHEMA_VERSION major.
    offset_ms: Milliseconds from session start. Integer. Never float.
    payload: Arbitrary JSON. Normalization rules may inspect it for disambiguation.
    """
    raw_type: RawEventType
    offset_ms: int
    payload: dict = field(default_factory=dict)
    schema_version: str = EVENT_SCHEMA_VERSION


# ---------------------------------------------------------------------------
# Normalization errors
# ---------------------------------------------------------------------------

class NormalizationError(ValueError):
    """
    Raised when a RawEvent cannot be normalized.

    Fail-loud policy: unknown or ambiguous events are rejected.
    Silently ignoring unknown events would allow new UI code to introduce
    invisible gaps in scoring coverage.
    """


# ---------------------------------------------------------------------------
# Normalization rules
# ---------------------------------------------------------------------------

# Static mapping: RawEventType → EventType | None
# None = DROP (not scored, not stored in canonical trace)
_STATIC_MAP: dict[RawEventType, EventType | None] = {
    RawEventType.LINK_HOVER:           EventType.HOVER_LINK,
    RawEventType.SENDER_HOVER:         EventType.HOVER_SENDER,
    RawEventType.ATTACHMENT_HOVER:     EventType.HOVER_ATTACHMENT,
    RawEventType.HEADER_INSPECT:       EventType.INSPECT_HEADERS,
    RawEventType.LINK_CLICK:           EventType.CLICK_LINK,
    RawEventType.CHANNEL_SWITCH:       EventType.CHANNEL_SWITCH,
    RawEventType.VERIFY_EXTERNAL:      EventType.VERIFY_EXTERNAL,
    RawEventType.TICKET_OPEN:          EventType.OPEN_TICKET,
    RawEventType.FORM_SUBMIT:          EventType.DECISION_SUBMIT,
    RawEventType.DECISION_CHANGE:      EventType.DECISION_CHANGE,
    RawEventType.SESSION_ABANDON:      EventType.ABANDON_SESSION,
    RawEventType.SESSION_CLOSE_SILENT: EventType.SILENT_CLOSE,
    # Attention signals: stored, but contribute to no scoring axis. Mapping
    # them to None would drop them, and the interface already emits them.
    RawEventType.EMAIL_OPEN:           EventType.EMAIL_OPEN,
    RawEventType.HOVER_BODY:           EventType.HOVER_BODY,
    RawEventType.SCROLL:               None,   # navigation noise — dropped
}

# Disambiguation table for BUTTON_CLICK
_BUTTON_CATEGORY_MAP: dict[str, EventType] = {
    "primary": EventType.DECISION_CHANGE,
    "context": EventType.CONTEXT_RETRIEVAL,
    "decoy":   EventType.DECOY_INTERACTION,
}


def _normalize_one(raw: RawEvent) -> "EventRecord | None":
    """
    Normalize a single RawEvent to an EventRecord.

    Returns None if the event should be dropped (e.g. SCROLL).
    Raises NormalizationError for unknown or ambiguous events.
    """
    from .scoring import EventRecord  # local import to avoid circular

    if raw.raw_type == RawEventType.BUTTON_CLICK:
        category = raw.payload.get("button_category", "")
        canonical_type = _BUTTON_CATEGORY_MAP.get(category)
        if canonical_type is None:
            raise NormalizationError(
                f"BUTTON_CLICK requires payload.button_category in "
                f"{sorted(_BUTTON_CATEGORY_MAP.keys())}, got {category!r}"
            )
        return EventRecord(
            event_type=canonical_type,
            offset_ms=raw.offset_ms,
            payload={k: v for k, v in raw.payload.items() if k != "button_category"},
        )

    if raw.raw_type not in _STATIC_MAP:
        raise NormalizationError(
            f"Unknown RawEventType {raw.raw_type!r}. "
            f"Add a mapping in event_normalizer._STATIC_MAP."
        )

    canonical_type = _STATIC_MAP[raw.raw_type]
    if canonical_type is None:
        return None  # dropped

    return EventRecord(
        event_type=canonical_type,
        offset_ms=raw.offset_ms,
        payload=raw.payload,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def normalize(raw: RawEvent) -> "EventRecord | None":
    """
    Normalize a single RawEvent.

    Returns EventRecord for scored events, None for dropped events.
    Raises NormalizationError for unknown events (fail loud).
    """
    return _normalize_one(raw)


def normalize_batch(raws: "list[RawEvent] | tuple[RawEvent, ...]") -> list["EventRecord"]:
    """
    Normalize a sequence of RawEvents, dropping navigation noise (SCROLL etc.).

    Ordena por offset_ms (sort ESTABLE) — DEBE coincidir con el orden que fija
    el path de creación (event_processing.normalize_events, que también ordena
    por offset_ms). Sin esto, un replay desde raw_events cuyos eventos no
    llegaron en orden cronológico produciría una secuencia distinta → distinto
    trace_hash y distinto score → el replay NO reproduciría la sesión original,
    rompiendo la invariante de reproducibilidad forense.

    El sort es estable: los empates (mismo offset_ms) preservan el orden de
    entrada, igual que en el path de creación.

    Raises NormalizationError on any unknown event.
    """
    from .scoring import EventRecord  # local import to avoid circular
    result: list[EventRecord] = []
    for raw in raws:
        canonical = _normalize_one(raw)
        if canonical is not None:
            result.append(canonical)
    result.sort(key=lambda e: e.offset_ms)
    return result


def explain_normalization(raw_type: RawEventType, payload: dict | None = None) -> str:
    """
    Human-readable explanation of how a raw event type normalizes.
    Used in debugging and developer documentation.
    """
    payload = payload or {}
    if raw_type == RawEventType.BUTTON_CLICK:
        cat = payload.get("button_category", "<missing>")
        mapped = _BUTTON_CATEGORY_MAP.get(cat)
        if mapped:
            return f"BUTTON_CLICK[{cat}] → {mapped.value}"
        return f"BUTTON_CLICK[{cat}] → NormalizationError (unknown category)"
    if raw_type not in _STATIC_MAP:
        return f"{raw_type.value} → NormalizationError (unknown raw type)"
    result = _STATIC_MAP[raw_type]
    if result is None:
        return f"{raw_type.value} → DROPPED (navigation noise)"
    return f"{raw_type.value} → {result.value}"
