"""
Branch resolution from the event history (2026-12-05).

The browser used to pick the branch by exact match of the final button code
against `branch.trigger`, which no compound trigger can ever equal. These
tests pin the server-side replacement, and the reachability test measures the
defect directly: 34 of 87 released branches were unreachable before.
"""
import glob
import json
from dataclasses import dataclass, field

import pytest

from backend.app.core.branch_resolution import (
    AMBIGUOUS,
    NO_DECISION,
    ambiguous_branch_pairs,
    parse_trigger,
    resolve_branch,
    unreachable_branches,
)
from backend.app.models.session import EventType


@dataclass
class Ev:
    """Stand-in for EventRecord: event_type, offset_ms, payload."""
    event_type: EventType
    offset_ms: int
    payload: dict = field(default_factory=dict)


def ctx(code: str, offset: int) -> Ev:
    return Ev(EventType.CONTEXT_RETRIEVAL, offset, {"button_code": code})


def submit(code: str, offset: int, claimed: str = "A") -> Ev:
    # `decision_path` is what the client used to assert. It must be ignored.
    return Ev(EventType.DECISION_SUBMIT, offset,
              {"button_code": code, "decision_path": claimed})


def load_case(pattern: str) -> dict:
    (path,) = glob.glob(f"cases/{pattern}")
    return json.load(open(path))


def button_codes(case: dict) -> set[str]:
    return {b["code"] for group in case["button_set"].values() for b in group}


# ---------------------------------------------------------------------------
# The original defect
# ---------------------------------------------------------------------------

class TestVerifiedUpdateIsNotCarelessUpdate:
    """JAN-002: branches A, C and B are the same action after zero, one and
    two verifications. Exact matching collapsed all three onto A."""

    def setup_method(self):
        self.tree = load_case("JAN-002_*.json")["decision_tree"]

    def test_bare_update_is_the_unverified_branch(self):
        out = resolve_branch(self.tree, [submit("ACTION_UPDATE_CBU", 100)])
        assert out.branch == "A"
        assert out.scorable

    def test_one_verification_then_update(self):
        out = resolve_branch(self.tree, [
            ctx("CTX_CALL_PROVIDER", 50),
            submit("ACTION_UPDATE_CBU", 100),
        ])
        assert out.branch == "C"

    def test_two_verifications_then_update_is_not_branch_a(self):
        """The exact regression: this session used to score as A."""
        out = resolve_branch(self.tree, [
            ctx("CTX_CHECK_PDF_SIGNATURE", 30),
            ctx("CTX_CALL_PROVIDER", 60),
            submit("ACTION_UPDATE_CBU", 100),
        ])
        assert out.branch == "B"
        assert "A" in out.candidates and "C" in out.candidates

    def test_the_clients_claimed_path_is_ignored(self):
        out = resolve_branch(self.tree, [
            ctx("CTX_CHECK_PDF_SIGNATURE", 30),
            ctx("CTX_CALL_PROVIDER", 60),
            submit("ACTION_UPDATE_CBU", 100, claimed="A"),
        ])
        assert out.branch == "B"

    def test_context_after_the_decision_earns_no_credit(self):
        """Verifying after deciding did not inform the decision."""
        out = resolve_branch(self.tree, [
            submit("ACTION_UPDATE_CBU", 100),
            ctx("CTX_CALL_PROVIDER", 200),
        ])
        assert out.branch == "A"


# ---------------------------------------------------------------------------
# Honest degradation
# ---------------------------------------------------------------------------

class TestAmbiguity:
    def test_incomparable_requirements_are_not_guessed(self):
        """JAN-003 C and E are both one check plus ACTION_REPORT. Doing both
        satisfies both; the definition does not distinguish the behaviour."""
        tree = load_case("JAN-003_*.json")["decision_tree"]
        out = resolve_branch(tree, [
            ctx("CTX_VERIFY_DOMAIN", 10),
            ctx("CTX_CHECK_HISTORY", 20),
            submit("ACTION_REPORT", 100),
        ])
        assert out.branch == AMBIGUOUS
        assert out.scorable is False
        assert set(out.candidates) == {"C", "E"}
        assert "CTX_VERIFY_DOMAIN" in out.reason

    def test_one_of_the_two_checks_resolves_cleanly(self):
        """Ambiguity must not leak into the unambiguous case."""
        tree = load_case("JAN-003_*.json")["decision_tree"]
        out = resolve_branch(tree, [
            ctx("CTX_VERIFY_DOMAIN", 10),
            submit("ACTION_REPORT", 100),
        ])
        assert out.scorable and out.branch != AMBIGUOUS


class TestNoDecision:
    def test_empty_history_is_no_decision(self):
        tree = load_case("JAN-002_*.json")["decision_tree"]
        out = resolve_branch(tree, [])
        assert out.branch == NO_DECISION
        assert out.scorable, "choosing nothing is an observed outcome"

    def test_context_only_branch_is_reachable(self):
        """JAN-001 D is verification with no action: a real terminal state."""
        tree = load_case("JAN-001_*.json")["decision_tree"]
        out = resolve_branch(tree, [ctx("CTX_VERIFY_CHANNEL", 10)])
        assert out.branch == "D"

    def test_an_unknown_action_matches_nothing(self):
        tree = load_case("JAN-002_*.json")["decision_tree"]
        assert resolve_branch(tree, [submit("ACTION_NOT_IN_THIS_CASE", 10)]).branch == NO_DECISION


# ---------------------------------------------------------------------------
# Grammar
# ---------------------------------------------------------------------------

class TestTriggerGrammar:
    def test_released_grammar_parses(self):
        spec = parse_trigger("B", "CTX_A + CTX_B + ACTION_X")
        assert spec.required_context == frozenset({"CTX_A", "CTX_B"})
        assert spec.terminal_action == "ACTION_X"

    def test_context_order_is_not_significant(self):
        assert (parse_trigger("B", "CTX_A + CTX_B + ACTION_X").required_context
                == parse_trigger("B", "CTX_B + CTX_A + ACTION_X").required_context)

    def test_two_actions_is_rejected_loudly(self):
        with pytest.raises(ValueError, match="non-context"):
            parse_trigger("X", "ACTION_A + ACTION_B")


# ---------------------------------------------------------------------------
# The released catalog
# ---------------------------------------------------------------------------

CASE_PATHS = sorted(glob.glob("cases/JAN-*.json"))


@pytest.mark.parametrize("path", CASE_PATHS, ids=lambda p: p.split("/")[-1][:7])
def test_every_satisfiable_branch_is_reachable(path):
    """Measures the fix. For each branch, synthesise the history its trigger
    describes and require resolution to reach it - or to report ambiguity,
    which is a declared definition defect, never a silent reassignment.
    """
    case = json.load(open(path))
    tree, codes = case["decision_tree"], button_codes(case)
    orphans = set(unreachable_branches(tree, codes))

    for key, branch in tree.items():
        if key in orphans:
            continue  # cannot be exercised: references a button the case lacks
        spec = parse_trigger(key, branch["trigger"])
        history = [ctx(code, 10 * i) for i, code in enumerate(sorted(spec.required_context))]
        if spec.terminal_action:
            history.append(submit(spec.terminal_action, 1000))
        out = resolve_branch(tree, history)
        assert out.branch in (key, AMBIGUOUS), (
            f"{path} branch {key}: trigger {branch['trigger']!r} resolved to {out.branch}"
        )
        if out.branch == AMBIGUOUS:
            assert not out.scorable


def test_the_catalogs_definition_defects_are_reported():
    """Pins what the diagnostics find today, so a content fix is visible as a
    change here rather than passing unnoticed."""
    orphans = {}
    ambiguous = {}
    for path in CASE_PATHS:
        case = json.load(open(path))
        name = path.split("/")[-1].split("_")[0]
        if found := unreachable_branches(case["decision_tree"], button_codes(case)):
            orphans[name] = found
        if pairs := ambiguous_branch_pairs(case["decision_tree"]):
            ambiguous[name] = pairs

    # JAN-005 G declares ACTION_IGNORE, which is not among its eleven buttons.
    assert orphans == {"JAN-005": ["G"]}, orphans
    assert len(ambiguous) == 12, sorted(ambiguous)
