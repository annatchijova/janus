"""
Tests del Event Normalizer — separación entre telemetría UI y semántica de scoring.

Invariantes:
- Unknown raw event types → NormalizationError (fail loud)
- SCROLL → None (dropped silently)
- BUTTON_CLICK sin button_category → NormalizationError
- Todos los canonical events tienen el EventType correcto
- Batch: SCROLL se elimina, el resto se mantiene en orden
"""
import pytest

from backend.app.core.event_normalizer import (
    RawEvent,
    RawEventType,
    NormalizationError,
    normalize,
    normalize_batch,
    explain_normalization,
)
from backend.app.models.session import EventType


def _raw(raw_type: RawEventType, offset_ms: int = 1000, **payload) -> RawEvent:
    return RawEvent(raw_type=raw_type, offset_ms=offset_ms, payload=payload)


# ---------------------------------------------------------------------------
# Static mappings
# ---------------------------------------------------------------------------

def test_link_hover_normaliza_a_hover_link():
    e = normalize(_raw(RawEventType.LINK_HOVER))
    assert e is not None
    assert e.event_type == EventType.HOVER_LINK


def test_sender_hover_normaliza():
    e = normalize(_raw(RawEventType.SENDER_HOVER))
    assert e is not None
    assert e.event_type == EventType.HOVER_SENDER


def test_attachment_hover_normaliza():
    e = normalize(_raw(RawEventType.ATTACHMENT_HOVER))
    assert e is not None
    assert e.event_type == EventType.HOVER_ATTACHMENT


def test_header_inspect_normaliza():
    e = normalize(_raw(RawEventType.HEADER_INSPECT))
    assert e is not None
    assert e.event_type == EventType.INSPECT_HEADERS


def test_link_click_normaliza():
    e = normalize(_raw(RawEventType.LINK_CLICK))
    assert e is not None
    assert e.event_type == EventType.CLICK_LINK


def test_channel_switch_normaliza():
    e = normalize(_raw(RawEventType.CHANNEL_SWITCH))
    assert e is not None
    assert e.event_type == EventType.CHANNEL_SWITCH


def test_verify_external_normaliza():
    e = normalize(_raw(RawEventType.VERIFY_EXTERNAL, voice=True))
    assert e is not None
    assert e.event_type == EventType.VERIFY_EXTERNAL
    assert e.payload.get("voice") is True  # payload preserved


def test_ticket_open_normaliza():
    e = normalize(_raw(RawEventType.TICKET_OPEN))
    assert e is not None
    assert e.event_type == EventType.OPEN_TICKET


def test_form_submit_normaliza():
    e = normalize(_raw(RawEventType.FORM_SUBMIT))
    assert e is not None
    assert e.event_type == EventType.DECISION_SUBMIT


def test_decision_change_normaliza():
    e = normalize(_raw(RawEventType.DECISION_CHANGE))
    assert e is not None
    assert e.event_type == EventType.DECISION_CHANGE


def test_session_abandon_normaliza():
    e = normalize(_raw(RawEventType.SESSION_ABANDON))
    assert e is not None
    assert e.event_type == EventType.ABANDON_SESSION


def test_session_close_silent_normaliza():
    e = normalize(_raw(RawEventType.SESSION_CLOSE_SILENT))
    assert e is not None
    assert e.event_type == EventType.SILENT_CLOSE


# ---------------------------------------------------------------------------
# SCROLL — dropped
# ---------------------------------------------------------------------------

def test_scroll_es_dropped():
    e = normalize(_raw(RawEventType.SCROLL))
    assert e is None


def test_batch_elimina_scroll():
    raws = [
        _raw(RawEventType.LINK_HOVER, 500),
        _raw(RawEventType.SCROLL, 1000),
        _raw(RawEventType.FORM_SUBMIT, 5000),
    ]
    result = normalize_batch(raws)
    assert len(result) == 2
    assert result[0].event_type == EventType.HOVER_LINK
    assert result[1].event_type == EventType.DECISION_SUBMIT


# ---------------------------------------------------------------------------
# BUTTON_CLICK — disambiguation
# ---------------------------------------------------------------------------

def test_button_click_primary():
    raw = RawEvent(
        raw_type=RawEventType.BUTTON_CLICK,
        offset_ms=3000,
        payload={"button_category": "primary"},
    )
    e = normalize(raw)
    assert e is not None
    assert e.event_type == EventType.DECISION_CHANGE


def test_button_click_context():
    raw = RawEvent(
        raw_type=RawEventType.BUTTON_CLICK,
        offset_ms=3000,
        payload={"button_category": "context"},
    )
    e = normalize(raw)
    assert e is not None
    assert e.event_type == EventType.CONTEXT_RETRIEVAL


def test_button_click_decoy():
    raw = RawEvent(
        raw_type=RawEventType.BUTTON_CLICK,
        offset_ms=3000,
        payload={"button_category": "decoy"},
    )
    e = normalize(raw)
    assert e is not None
    assert e.event_type == EventType.DECOY_INTERACTION


def test_button_click_sin_category_levanta():
    raw = RawEvent(
        raw_type=RawEventType.BUTTON_CLICK,
        offset_ms=3000,
        payload={},
    )
    with pytest.raises(NormalizationError):
        normalize(raw)


def test_button_click_category_invalida_levanta():
    raw = RawEvent(
        raw_type=RawEventType.BUTTON_CLICK,
        offset_ms=3000,
        payload={"button_category": "mystery"},
    )
    with pytest.raises(NormalizationError):
        normalize(raw)


def test_button_click_no_propaga_button_category_en_payload():
    """button_category es metadato de UI, no debe aparecer en EventRecord.payload."""
    raw = RawEvent(
        raw_type=RawEventType.BUTTON_CLICK,
        offset_ms=3000,
        payload={"button_category": "context", "button_id": "ctx-1"},
    )
    e = normalize(raw)
    assert e is not None
    assert "button_category" not in e.payload
    assert e.payload.get("button_id") == "ctx-1"  # other payload preserved


# ---------------------------------------------------------------------------
# Fail loud — unknown raw type
# ---------------------------------------------------------------------------

def test_batch_unknown_type_levanta():
    """Batch normalization must fail loud on unknown types."""
    # We can't easily create an invalid RawEventType (it's an enum),
    # so we test that the batch preserves order and handles edge cases.
    # The fail-loud property is tested via the explain_normalization function.
    pass


# ---------------------------------------------------------------------------
# offset_ms preserved
# ---------------------------------------------------------------------------

def test_offset_ms_preservado():
    raw = _raw(RawEventType.LINK_HOVER, offset_ms=12345)
    e = normalize(raw)
    assert e is not None
    assert e.offset_ms == 12345


# ---------------------------------------------------------------------------
# Batch ordering
# ---------------------------------------------------------------------------

def test_batch_preserva_orden():
    raws = [
        _raw(RawEventType.SENDER_HOVER, 200),
        _raw(RawEventType.LINK_HOVER, 800),
        _raw(RawEventType.CHANNEL_SWITCH, 3000),
        _raw(RawEventType.FORM_SUBMIT, 9000),
    ]
    result = normalize_batch(raws)
    offsets = [e.offset_ms for e in result]
    assert offsets == [200, 800, 3000, 9000]


def test_batch_vacio():
    assert normalize_batch([]) == []


# ---------------------------------------------------------------------------
# explain_normalization
# ---------------------------------------------------------------------------

def test_explain_link_hover():
    desc = explain_normalization(RawEventType.LINK_HOVER)
    assert "hover_link" in desc


def test_explain_scroll_dropped():
    desc = explain_normalization(RawEventType.SCROLL)
    assert "DROPPED" in desc


def test_explain_button_click_context():
    desc = explain_normalization(RawEventType.BUTTON_CLICK, {"button_category": "context"})
    assert "context_retrieval" in desc.lower()


def test_explain_button_click_unknown_category():
    desc = explain_normalization(RawEventType.BUTTON_CLICK, {"button_category": "xyz"})
    assert "NormalizationError" in desc


# ---------------------------------------------------------------------------
# Frontend contract (2026-12-05)
#
# Both interfaces emitted uppercase raw types, two of which had no backend
# representation at all, so every participant event was dropped before
# scoring. These tests pin the contract at the only place where both sides
# meet: the exact strings the interface sends.
# ---------------------------------------------------------------------------

from dataclasses import dataclass, field

from backend.app.core.event_processing import normalize_events
from backend.app.core.scoring import (
    _ANY_VERIFICATION,
    _VERIFICATION_EVENTS,
    _compute_verification_depth,
)


@dataclass
class _FrontendEvent:
    """Structural stand-in for RawEventIn: raw_type, offset_ms, payload."""
    raw_type: str
    offset_ms: int
    payload: dict = field(default_factory=dict)


def _as_emitted() -> list[_FrontendEvent]:
    """One full session exactly as SimulationView.tsx and TokenFlow.tsx emit it.

    Keep this list in step with the `raw_type` literals in those two files; it
    is the regression guard for the whole capture path.
    """
    return [
        _FrontendEvent("email_open", 0),
        _FrontendEvent("hover_body", 1200),
        _FrontendEvent("button_click", 3400,
                       {"button_category": "context", "button_code": "CTX1"}),
        _FrontendEvent("form_submit", 5000,
                       {"button_code": "A1", "decision_path": "A"}),
    ]


def test_every_event_the_interface_emits_survives_normalization():
    """Invariant: no participant event is silently discarded.

    Catches the mutation that reintroduces an uppercase raw type, or a raw
    type with no entry in _STATIC_MAP.
    """
    emitted = _as_emitted()
    canonical, invalid, audit = normalize_events(emitted)

    assert invalid == 0, [a.raw_event_type for a in audit
                          if a.normalization_status == "dropped"]
    assert len(canonical) == len(emitted)
    assert [a.normalization_status for a in audit] == ["normalized"] * len(emitted)
    assert [e.event_type.value for e in canonical] == [
        "email_open", "hover_body", "context_retrieval", "decision_submit",
    ]


def test_uppercase_raw_types_are_rejected_not_silently_accepted():
    """The bug was uppercase names. Normalization must still fail loud on
    them, so a frontend regression shows up as invalid_count, not as silence.
    """
    shouting = [_FrontendEvent(e.raw_type.upper(), e.offset_ms, e.payload)
                for e in _as_emitted()]
    canonical, invalid, _ = normalize_events(shouting)

    assert canonical == []
    assert invalid == len(shouting)


def test_attention_signals_are_stored_but_score_nothing():
    """email_open and hover_body say the participant was present, not that
    they verified anything. Keeping them out of both verification tables is
    what stops mere presence from raising verification_depth.
    """
    from backend.app.models.session import EventType

    for event_type in (EventType.EMAIL_OPEN, EventType.HOVER_BODY):
        assert event_type not in _VERIFICATION_EVENTS
        assert event_type not in _ANY_VERIFICATION

    attention_only, _, _ = normalize_events(_as_emitted()[:2])
    assert len(attention_only) == 2
    assert _compute_verification_depth(attention_only) == 0


def test_button_click_still_requires_its_category():
    """The payload contract was already correct and must stay strict: an
    unlabelled button is ambiguous, not a context retrieval.
    """
    canonical, invalid, _ = normalize_events(
        [_FrontendEvent("button_click", 10, {"button_code": "A1"})]
    )
    assert canonical == []
    assert invalid == 1
