"""
Branch resolution — which decision_tree branch a session actually took.

Why this exists
---------------
The branch used to be chosen in the browser, by exact string match of the
final button code against `branch.trigger`:

    Object.entries(decision_tree).find(([, b]) => b.trigger === code)

A compound trigger such as "CTX_CALL_PROVIDER + ACTION_UPDATE_CBU" can never
equal a single button code, so every compound branch was unreachable and the
first simple branch absorbed those sessions instead. Measured over the sixteen
released cases, 34 of 87 branches (39%) could not be reached, and they were
systematically the ones that require verifying before acting. A participant
who called the supplier, checked the signature and then updated the account
was scored as one who updated without checking anything — the bias ran in the
exact direction that invalidates the measurement.

Resolution is therefore done here, on the server, from the ordered event
history, and the client's `decision_path` is not consulted.

Trigger grammar (as released, all sixteen cases)
------------------------------------------------
    ACTION_X                      acted without verifying        (52 branches)
    CTX_A + ACTION_X              verified once, then acted      (24)
    CTX_A + CTX_B + ACTION_X      verified twice, then acted      (9)
    CTX_A                         verified and took no action     (2)

`+` is the only separator. Exactly one non-CTX component, always last, except
for the two context-only branches. Context order is not significant: no two
branches differ only by the order of their context codes, so the requirement
is a set.

Ambiguity is not resolved by guessing
-------------------------------------
Twelve of the sixteen cases declare branches whose context requirements are
incomparable for the same action, for example in JAN-003:

    C: CTX_VERIFY_DOMAIN + ACTION_REPORT
    E: CTX_CHECK_HISTORY + ACTION_REPORT

A participant who performs both checks and then reports satisfies both equally,
and neither is more specific. Picking one would attach a behavioural profile to
the order of keys in a JSON file. Such a session resolves to AMBIGUOUS and is
reported as not scorable, so it is excluded from rates rather than silently
assigned. That is a defect in the case definition, which `unreachable_branches`
and `ambiguous_branch_pairs` are here to surface.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import TYPE_CHECKING, Any, Sequence

from ..models.session import EventType

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .scoring import EventRecord

# Sentinels. Neither is a branch key: keys are single letters in every case.
NO_DECISION = "NONE"
AMBIGUOUS = "AMBIGUOUS"

_CONTEXT_PREFIX = "CTX_"
_TRIGGER_SEPARATOR = "+"


@dataclass(frozen=True)
class BranchSpec:
    """A parsed trigger: what the branch requires to be the one taken."""
    key: str
    required_context: frozenset[str]
    terminal_action: str | None   # None for a verified-but-did-not-act branch


@dataclass(frozen=True)
class BranchResolution:
    """
    Outcome of resolution.

    branch:    a decision_tree key, NO_DECISION, or AMBIGUOUS
    scorable:  False for AMBIGUOUS. NO_DECISION is scorable - choosing nothing
               is a real observed outcome, unlike an undecidable definition.
    candidates: every branch satisfied by the history, for the audit trail
    reason:    short machine-stable explanation
    """
    branch: str
    scorable: bool
    candidates: tuple[str, ...]
    reason: str


def parse_trigger(key: str, trigger: str) -> BranchSpec:
    """Parse one `trigger` string into a BranchSpec."""
    parts = [p.strip() for p in str(trigger).split(_TRIGGER_SEPARATOR) if p.strip()]
    context = frozenset(p for p in parts if p.startswith(_CONTEXT_PREFIX))
    actions = [p for p in parts if not p.startswith(_CONTEXT_PREFIX)]
    if len(actions) > 1:
        raise ValueError(
            f"branch {key!r} declares {len(actions)} non-context components "
            f"({actions}); the released grammar allows at most one"
        )
    return BranchSpec(
        key=key,
        required_context=context,
        terminal_action=actions[0] if actions else None,
    )


def _trigger_of(branch: Any) -> str:
    """Read `trigger` from either shape of decision tree.

    The case JSON gives plain dicts; case_adapter gives DecisionBranch
    objects. Resolution is called with both - the raw tree in tests and
    diagnostics, the adapted one in the API - so it accepts either rather
    than forcing a conversion at every call site.
    """
    if isinstance(branch, dict):
        return str(branch.get("trigger", ""))
    return str(getattr(branch, "trigger", "") or "")


def parse_decision_tree(decision_tree: dict) -> list[BranchSpec]:
    return [parse_trigger(key, _trigger_of(branch))
            for key, branch in decision_tree.items()]


def _button_code(event: Any) -> str:
    payload = getattr(event, "payload", None) or {}
    code = payload.get("button_code")
    return code if isinstance(code, str) else ""


def resolve_branch(
    decision_tree: dict,
    events: Sequence["EventRecord"],
) -> BranchResolution:
    """
    Resolve the branch taken, from the ordered event history.

    The final action is the button code of the last DECISION_SUBMIT. Context
    codes are the button codes of CONTEXT_RETRIEVAL events that occur before
    that submit - a check performed after deciding did not inform the decision
    and must not earn credit for it.
    """
    ordered = sorted(events, key=lambda e: getattr(e, "offset_ms", 0))

    submit_index: int | None = None
    for index, event in enumerate(ordered):
        if event.event_type == EventType.DECISION_SUBMIT:
            submit_index = index          # last one wins
    final_action = _button_code(ordered[submit_index]) if submit_index is not None else ""

    horizon = ordered if submit_index is None else ordered[:submit_index]
    observed_context = {
        _button_code(e) for e in horizon
        if e.event_type == EventType.CONTEXT_RETRIEVAL and _button_code(e)
    }

    satisfied = [
        spec for spec in parse_decision_tree(decision_tree)
        if spec.required_context <= observed_context
        and (spec.terminal_action or "") == final_action
    ]
    if not satisfied:
        return BranchResolution(
            branch=NO_DECISION,
            scorable=True,
            candidates=(),
            reason="no branch matches the observed action and context",
        )

    # Keep only the maximal requirements: a branch demanding strictly more
    # context than another describes the same session more precisely.
    maximal = [
        spec for spec in satisfied
        if not any(other.required_context > spec.required_context
                   for other in satisfied)
    ]
    if len(maximal) == 1:
        return BranchResolution(
            branch=maximal[0].key,
            scorable=True,
            candidates=tuple(sorted(s.key for s in satisfied)),
            reason="unique most-specific branch",
        )

    return BranchResolution(
        branch=AMBIGUOUS,
        scorable=False,
        candidates=tuple(sorted(s.key for s in maximal)),
        reason=(
            "incomparable branch requirements: "
            + " | ".join(
                f"{s.key}={sorted(s.required_context)}" for s in sorted(maximal, key=lambda x: x.key)
            )
            + " - the case definition does not distinguish this behaviour"
        ),
    )


# ---------------------------------------------------------------------------
# Case-definition diagnostics
#
# Resolution cannot repair a definition that no session can satisfy. These
# report such defects instead of hiding them behind a fallback.
# ---------------------------------------------------------------------------

def unreachable_branches(decision_tree: dict, button_codes: set[str]) -> list[str]:
    """Branches that reference a code the case does not offer, so no
    participant can ever take them."""
    unreachable = []
    for spec in parse_decision_tree(decision_tree):
        needed = set(spec.required_context)
        if spec.terminal_action:
            needed.add(spec.terminal_action)
        if not needed <= button_codes:
            unreachable.append(spec.key)
    return unreachable


def ambiguous_branch_pairs(decision_tree: dict) -> list[tuple[str, str]]:
    """Pairs sharing a terminal action whose context requirements are
    incomparable, so a sufficiently thorough participant satisfies both."""
    specs = parse_decision_tree(decision_tree)
    pairs = []
    for left, right in combinations(specs, 2):
        if left.terminal_action != right.terminal_action:
            continue
        a, b = left.required_context, right.required_context
        if not (a < b or b < a):
            pairs.append(tuple(sorted((left.key, right.key))))
    return sorted(set(pairs))
