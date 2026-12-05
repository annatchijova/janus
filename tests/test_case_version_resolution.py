"""Stored session hashes must select the exact case definition used at scoring."""

from pathlib import Path

import pytest

from backend.app.core.case_adapter import (
    CaseVersionUnavailable,
    load_case,
    load_case_for_session,
)
from backend.app.core.scoring import EventRecord, score_session
from backend.app.models.session import BehavioralProfile, EventType


CASES_DIR = Path(__file__).resolve().parents[1] / "cases"
CURRENT = CASES_DIR / "JAN-015_renovacion_saas_legitima.json"
HISTORICAL = CASES_DIR / "history/JAN-015_renovacion_saas_legitima_v1.0.0.json"


def test_historical_hash_selects_original_branch_definition():
    current = load_case(CURRENT)
    historical = load_case(HISTORICAL)
    assert current.sha256 != historical.sha256

    selected = load_case_for_session(current, historical.sha256, CASES_DIR)
    assert selected.sha256 == historical.sha256
    assert selected.decision_tree["E"].behavioral_profile == "PARALISIS_OPERACIONAL"
    assert current.decision_tree["E"].behavioral_profile == "NO_ACTION_REQUIRED"

    events = [EventRecord(
        EventType.DECISION_SUBMIT, 100, payload={"button_code": "ACTION_IGNORE"},
    )]
    old_result = score_session(
        events, "E", selected.to_scoring_branches(), selected.context_graph_raw,
    )
    current_result = score_session(
        events, "E", current.to_scoring_branches(), current.context_graph_raw,
    )
    assert old_result.behavioral_profile is BehavioralProfile.PARALISIS_OPERACIONAL
    assert current_result.behavioral_profile is BehavioralProfile.NO_ACTION_REQUIRED


def test_current_hash_uses_current_case():
    current = load_case(CURRENT)
    assert load_case_for_session(current, current.sha256, CASES_DIR) is current


def test_unknown_hash_fails_closed(tmp_path):
    current = load_case(CURRENT)
    with pytest.raises(CaseVersionUnavailable, match="JAN-015"):
        load_case_for_session(current, "0" * 64, tmp_path)
