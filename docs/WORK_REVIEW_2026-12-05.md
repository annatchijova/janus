# Janus work review — 2026-12-05

## Scope and branch state

This review used the live `main` tree after `git fetch origin --prune`.
`main` matched `origin/main` at `c7d1107` before the changes below.
`git branch -r --no-merged main` returned no branches. The four named
`origin/claude/*` branches are ancestors of `main`; the narration branch is an
older snapshot, not a source of unmerged work. This is a statement about the
remote references fetched on this date, not about future remote changes.

## Verified findings and changes

1. **Test imports.** Observation: `pytest -q` could not import `backend`, and
   `python3 -m pytest -q` could not import `app` from three test files. Expected:
   the repository's tests collect from the root using one module identity.
   Hypothesis: legacy `app.*` imports and an absent pytest root path caused
   the split. The counterhypothesis, a missing dependency, did not explain why
   `PYTHONPATH=.:backend` collected and passed the focused tests. All remaining
   `app.*` imports in those tests now use `backend.app.*`, and pytest adds the
   repository root to its path.
2. **Vector attribution.** Observation: organizational text ranked cases by
   `fall_rate` but called the associated vector labels "most effective".
   Expected: effectiveness of one vector requires comparable variants that
   isolate it. The simpler explanation that a case's vector list was an
   experimental attribution failed against the live code: the list is case
   metadata and a case can contain several vectors. The section now reports
   observed case fall rates and explicitly limits the vector labels to
   descriptive conditions.
3. **Unvalidated reassurance.** Observation: the report said indicators were
   within "reasonable ranges" when no configured threshold fired. No
   validated reference ranges are present. The fallback now reports only the
   threshold outcome and recommends reviewing case mix and comparable rounds.

The narrative tests were changed first and failed on the old wording (three
expected failures). After the change, `pytest -q` outside the sandbox reported
**775 passed, 2 skipped, 1 warning**. The two skipped tests require the
optional `weasyprint` package; the warning comes from a deliberate invalid
case-hash fixture. Inside this sandbox, `asyncio.to_thread` hangs during
`asyncio.run` shutdown, so the full suite was run outside it. These results
verify code behavior in this environment; they do not validate the report's
psychometric interpretation or a production deployment.

## Open work, with current evidence

| Item | Evidence and next check |
| --- | --- |
| JAN-015 no-action semantics | The email says continuing the plan requires no action, while `ACTION_IGNORE` assumes fraud and branch E assigns `PARALISIS_OPERACIONAL`. The current profiles cannot express an intentional, legitimate no-op without also claiming verification or paralysis. Define that outcome before changing a sealed score. |
| Reporting gap | `IDEAS/PRODUCT_AND_REPORT_REVIEW.md` finding 4 identifies that private verification can clear `silent_system_failure`, and the metric lacks case-level reporting eligibility. Define eligible opportunities and test actual reporting events. |
| Composite score | The same review's finding 3 reproduces equal DIUCP values for safe and dangerous final actions at maximum verification. Show the axes separately and revisit the formula only with a defined measurement claim. |
| Trend comparability | The same review's finding 6 notes that changed benign/malicious case mix can change an overall rate without a change in behavior. Define eligible denominators and matched case families before comparing rounds. |
| Product validation | The proposed cases in `IDEAS/` are content drafts, not released simulator JSON. The buyer and measurement questions in `docs/RESEARCH_QUESTIONS.md` still require participant and buyer evidence. |
| Deployment settings | `PENDIENTES.md` lists HMAC, rate-limit storage, JWT and DB-pool settings. Their production values cannot be inferred from this repository; verify them in the deployment environment before claiming those guarantees. |

Skills used: `abductive-engineering`, `audit-before-patch`,
`claim-provenance-discipline`, `falsifiable-testing`, `git-discipline`,
`honest-degradation`, `surgical-patcher`.
