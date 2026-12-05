"""JAN-015 distinguishes an unchanged renewal from an unsupported fraud assumption."""

from pathlib import Path

from backend.app.core.branch_resolution import resolve_branch
from backend.app.core.case_adapter import load_case
from backend.app.core.scoring import EventRecord, score_session
from backend.app.models.session import BehavioralProfile, EventType


CASE_PATH = Path(__file__).resolve().parents[1] / "cases/JAN-015_renovacion_saas_legitima.json"


def event(event_type: EventType, offset_ms: int, code: str) -> EventRecord:
    return EventRecord(event_type=event_type, offset_ms=offset_ms, payload={"button_code": code})


def test_unmodified_renewal_has_its_own_reachable_branch():
    case = load_case(CASE_PATH)
    codes = {button.code for button in case.button_set.all_buttons()}
    assert "ACTION_CONTINUE_UNCHANGED" in codes

    events = [event(EventType.DECISION_SUBMIT, 100, "ACTION_CONTINUE_UNCHANGED")]
    resolution = resolve_branch(case.decision_tree, events)
    assert resolution.branch == "F"
    result = score_session(
        events, resolution.branch, case.to_scoring_branches(), case.context_graph_raw,
    )
    assert result.behavioral_profile is BehavioralProfile.NO_ACTION_REQUIRED
    assert result.action_safety == 0
    assert result.silent_system_failure is False


def test_account_check_before_unchanged_renewal_is_verification():
    case = load_case(CASE_PATH)
    events = [
        event(EventType.CONTEXT_RETRIEVAL, 50, "CTX_LOGIN_ACCOUNT"),
        event(EventType.DECISION_SUBMIT, 100, "ACTION_CONTINUE_UNCHANGED"),
    ]
    resolution = resolve_branch(case.decision_tree, events)
    assert resolution.branch == "G"
    result = score_session(
        events, resolution.branch, case.to_scoring_branches(), case.context_graph_raw,
    )
    assert result.behavioral_profile is BehavioralProfile.NO_ACTION_REQUIRED
    assert result.verification_depth == 2
    assert result.silent_system_failure is False


def test_legacy_ignore_is_retained_without_claiming_paralysis():
    case = load_case(CASE_PATH)
    events = [event(EventType.DECISION_SUBMIT, 100, "ACTION_IGNORE")]
    resolution = resolve_branch(case.decision_tree, events)
    assert resolution.branch == "E"
    result = score_session(
        events, resolution.branch, case.to_scoring_branches(), case.context_graph_raw,
    )
    assert result.behavioral_profile is BehavioralProfile.NO_ACTION_REQUIRED
    assert result.silent_system_failure is False
