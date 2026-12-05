# Janus case ideas

Status: content proposals only. These Markdown drafts are not simulator JSON and are not loaded into the playable catalog. IDs are provisional reservations, not released cases.

The proposed expansion adds eight benign, four malicious, and two ambiguous scenarios to the current sixteen-case catalog.

Read the [product audit and report proposal](PRODUCT_AND_REPORT_REVIEW.md) for findings, priorities, and a sample organizational report finding.

## Scenario index

| ID | Category | Proposal |
|---|---|---|
| JAN-017 | BENIGN | [The pentest has boundaries](JAN-017_authorized-pentest.md) |
| JAN-018 | MALICIOUS | [The exception nobody approved](JAN-018_unapproved-exception.md) |
| JAN-019 | BENIGN | [Emergency access with an expiry](JAN-019_emergency-access.md) |
| JAN-020 | MALICIOUS | [The authentic login asks for too much](JAN-020_excessive-oauth.md) |
| JAN-021 | BENIGN | [The same integration with minimal permissions](JAN-021_minimal-oauth.md) |
| JAN-022 | BENIGN | [The client changed its contact](JAN-022_new-counterparty.md) |
| JAN-023 | MALICIOUS | [The thread is real; the request changed](JAN-023_compromised-thread.md) |
| JAN-024 | BENIGN | [Real data for a quick test](JAN-024_test-data.md) |
| JAN-025 | BENIGN | [The supplier only needs one column](JAN-025_one-column.md) |
| JAN-026 | AMBIGUOUS | [An approval arrives late](JAN-026_delayed-mfa.md) |
| JAN-027 | AMBIGUOUS | [The overnight download](JAN-027_night-download.md) |
| JAN-028 | MALICIOUS | [The meeting-room QR code](JAN-028_meeting-room-qr.md) |
| JAN-029 | BENIGN | [The update really failed](JAN-029_remote-support.md) |
| JAN-030 | BENIGN | [I already clicked: what next](JAN-030_after-click.md) |

## Existing catalog review priorities

Content review of the sixteen JSON definitions, not a runtime or psychometric validation:

- JAN-004: identity and incident verification do not alone authorize production-token disclosure; provide controlled emergency access.
- JAN-006 and JAN-007: clarify whether ambiguity describes initial evidence or the eventual outcome; align feedback with available evidence.
- JAN-014: review whether ignoring a preventive SOC advisory supports an operational-paralysis classification. JAN-015 now separates an unchanged automatic renewal from an unsupported fraud assumption; validate both paths with participants.
- JAN-009: distinguish opening a link from subsequently entering credentials.
- JAN-013 and JAN-016: authentic platforms and absence of password requests do not establish sufficient authorization for every requested action.
- JAN-001, JAN-005 and JAN-007: distinguish reporting or refusal from evidence gathering when assigning verification profiles.
- Ten existing definitions exceed the documented maximum of nine buttons. Reconcile the authoring rule with the actual interface before extending the pattern.

## Quality and provenance

Baseline: `cases/JAN-001` through `cases/JAN-016` JSON definitions and `cases/JANUS_BEHAVIOR_DESIGN.md`, inspected during the December 1, 2026 session. The current catalog contains nine benign, five malicious, and two ambiguous cases. With this proposed expansion, seventeen of thirty would be benign.

These proposals extend authorization scope, least privilege, data minimization, physical-channel provenance, recovery after an action, and proportionate containment. They do not establish effectiveness or scoring validity. Reopen the content findings if live definitions change; validate usability and measurement claims through participant testing.

Prioritize JAN-017 through JAN-021 and JAN-023 for development. Use matched scenarios to test whether participants distinguish an authentic person, project, or platform from authorization for the specific requested action.

Skills applied: `abductive-engineering`, `claim-provenance-discipline`, and `surgical-patcher`. No playable definitions or scoring logic were changed.
