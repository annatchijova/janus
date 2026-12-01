# JAN-020 — The authentic login asks for too much

Status: proposed scenario; not implemented or calibrated.
Category: MALICIOUS. Difficulty: provisional, pending participant testing.

## Scene

A meeting organizer opens a genuine identity-provider consent screen but requests mailbox access and persistent authorization.

## Independent evidence

The application identifier is not approved; requested scopes exceed scheduling needs. The authentication domain is genuine.

## Decision paths

- Proportionate response: Cancel consent and report the application identifier and requested permissions.
- Unsupported shortcut: Approve because the identity-provider domain is authentic.
- Misleading alternative: Conclude that an authentic login page proves the recipient application is safe.
- Delay or silence: record what exposure or operational cost remains; do not automatically classify inaction as failure.

## What Janus should observe

Record evidence consulted before action, verification-channel independence, authorization scope, action sequence, reporting when justified, and whether the participant completes the legitimate task safely. A protective refusal alone does not demonstrate verification.

## Authoring requirements

Provide a plausible innocent explanation and a check capable of refuting it. Make necessary context available to the participant. For ambiguous scenarios, preserve uncertainty until sufficient evidence is obtained; do not invent a hidden definitive verdict in the feedback. Attribute consequences only to actions actually selected: opening a link is not credential submission. Avoid inferring personality or neurotype from behavior.

Before release, write bilingual participant-facing material, define five to nine neutral action/context buttons, map reachable decision branches, and review deterministic scoring compatibility. Include a legitimate completion path where appropriate and bounded reporting/containment paths. These requirements remain unverified in this draft.
