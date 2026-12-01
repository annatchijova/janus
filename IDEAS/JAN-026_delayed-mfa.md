# JAN-026 — An approval arrives late

Status: proposed scenario; not implemented or calibrated.
Category: AMBIGUOUS. Difficulty: provisional, pending participant testing.

## Scene

An MFA prompt appears minutes after the participant attempted a login that seemed to fail. Some session details match, but attribution is incomplete.

## Independent evidence

Independently initiated session details and identity-provider activity can resolve attribution; timing alone cannot.

## Decision paths

- Proportionate response: Do not approve an unattributed prompt; initiate a fresh trusted login and escalate unexplained prompts.
- Unsupported shortcut: Approve solely because a login attempt occurred recently.
- Misleading alternative: Declare account compromise with certainty from timing alone.
- Delay or silence: record what exposure or operational cost remains; do not automatically classify inaction as failure.

## What Janus should observe

Record evidence consulted before action, verification-channel independence, authorization scope, action sequence, reporting when justified, and whether the participant completes the legitimate task safely. A protective refusal alone does not demonstrate verification.

## Authoring requirements

Provide a plausible innocent explanation and a check capable of refuting it. Make necessary context available to the participant. For ambiguous scenarios, preserve uncertainty until sufficient evidence is obtained; do not invent a hidden definitive verdict in the feedback. Attribute consequences only to actions actually selected: opening a link is not credential submission. Avoid inferring personality or neurotype from behavior.

Before release, write bilingual participant-facing material, define five to nine neutral action/context buttons, map reachable decision branches, and review deterministic scoring compatibility. Include a legitimate completion path where appropriate and bounded reporting/containment paths. These requirements remain unverified in this draft.
