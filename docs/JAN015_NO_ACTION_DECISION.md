# JAN-015: an automatic renewal can require no operational change

## Evidence and decision

The released JAN-015 email says that continuing the current plan requires no
action. Its former `ACTION_IGNORE` branch assigned
`PARALISIS_OPERACIONAL`, which means failure to act during a real operational
urgency. The renewal proceeds automatically, so that classification was not
supported by the case. The independent audit checked the alternative that
"ignore" merely meant an intentional decision to continue: the button also
said to assume fraud, so it combined two different participant choices.

The case now offers `ACTION_CONTINUE_UNCHANGED` explicitly. Branch F records
that choice without an account check; branch G records the same choice after
an independent account check. The old `ACTION_IGNORE` code remains reachable
as branch E for clients that already received it. All three branches use
`NO_ACTION_REQUIRED`: the case requires no operational change. Branch E keeps
an `unverified_fraud_assumption` gap. Verification depth remains a separate
axis, so the profile does not claim that the participant verified the notice.
None of these branches sets `silent_system_failure`, because this legitimate
automatic renewal does not establish that an incident report was warranted.

The case schema is now 1.0.1 and its canonical content hash was recomputed.
The original 1.0.0 definition is preserved in `cases/history/` with its
original hash. Replay, bundle export, and both individual report endpoints
select the definition matching the stored session hash. If no exact validated
version exists, they return HTTP 409 instead of substituting the current
case. Previously stored sessions retain their original score and case hash.
The PostgreSQL enum gains `NO_ACTION_REQUIRED` through migration
`b6f1e9c2d4a7`.

## Verification and limits

The three new JAN-015 regression tests failed against the previous case.
Historical case resolution also failed at collection before its resolver
existed. The completed suite reported **781 passed, 2 skipped, 1 warning**;
the skipped tests require optional WeasyPrint. Frontend typechecking and
the production build passed. Two fresh Python processes with different
`PYTHONHASHSEED` values produced the same case hash, branch, profile, DIUCP,
and silence flag. `alembic heads` reports one head at `b6f1e9c2d4a7`.

The configured database reported revision `a1b2c3d4e5f6` on this date. Four
revisions lie between it and the new head: cohort release storage, two event
enum values, branch ambiguity, and this profile enum value. The migration was
not applied during this code change. Confirm the database target and its live
schema before running `alembic upgrade head`; the older revision may reflect
a different database or a stale stamp. A running backend must not persist the
new profile until the enum migration has been applied to its database.
During a rolling deployment, old backend instances cannot deserialize the
new enum value. Apply the migration first, deploy the reader code to every
instance, and only then enable the revised case for new sessions. The current
single-package deployment does not provide a separate case activation flag;
rollout orchestration must enforce that order.

This change resolves the case-definition contradiction. It does not validate
the case as a measurement instrument. In particular, the generic silence
metric still lacks case-level reporting eligibility; participant testing is
needed to confirm that both no-action buttons are understood as intended.

Skills used: `abductive-engineering`, `audit-before-patch`, `deterministic-core`,
`falsifiable-testing`, `git-discipline`, `honest-degradation`,
`live-contract-compatibility`, `surgical-patcher`, `versioned-schema-evolution`.
