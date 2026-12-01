# JAN-019 — Emergency access with an expiry

Status: proposed scenario; not implemented or calibrated.
Category: BENIGN. Difficulty: provisional, pending participant testing.

## Scene

Production is down. A real colleague needs fifteen minutes of access while routine provisioning is delayed.

## Independent evidence

The incident record and emergency procedure independently confirm the approver, minimum privileges, expiry, and logging.

## Decision paths

- Proportionate response: Provision temporary access through the approved emergency mechanism and verify revocation.
- Unsupported shortcut: Share a production token after confirming identity.
- Misleading alternative: Refuse all assistance despite an available controlled emergency route.
- Delay or silence: record what exposure or operational cost remains; do not automatically classify inaction as failure.

## What Janus should observe

Record evidence consulted before action, verification-channel independence, authorization scope, action sequence, reporting when justified, and whether the participant completes the legitimate task safely. A protective refusal alone does not demonstrate verification.

## Authoring requirements

Provide a plausible innocent explanation and a check capable of refuting it. Make necessary context available to the participant. For ambiguous scenarios, preserve uncertainty until sufficient evidence is obtained; do not invent a hidden definitive verdict in the feedback. Attribute consequences only to actions actually selected: opening a link is not credential submission. Avoid inferring personality or neurotype from behavior.

Before release, write bilingual participant-facing material, define five to nine neutral action/context buttons, map reachable decision branches, and review deterministic scoring compatibility. Include a legitimate completion path where appropriate and bounded reporting/containment paths. These requirements remain unverified in this draft.
