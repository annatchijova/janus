# Janus product review and proposed organizational report

December 1, 2026. This review covers the product idea, case library, participant interfaces, event capture, scoring and organizational reporting. The proposed changes are open work.

## Product judgment

The strongest use of Janus is to test whether a team can verify a sensitive request and still complete legitimate work. Consider the paired supplier bank-account cases. Calling a previously registered number makes sense in both. The evidence from the call should lead to two different final actions. Blocking both changes creates an operational problem. Processing both creates a control problem. A click rate conceals that distinction.

Preserve matched cases, feedback on observable conduct, deterministic computation, replay and cohort privacy controls. The report already has safeguards for small and overlapping cohorts. A seal helps reconstruct how a result was produced. Evidence for the validity of the interpretation remains a separate requirement. The chosen DIUCP weights, test–retest reliability and relationship to real outcomes are open questions in the [research agenda](../docs/RESEARCH_QUESTIONS.md).

The current report is too weak a basis for allocating budget. Pause catalog expansion and PDF presentation work until the capture and branch-selection issues below are resolved.

## Findings and proposed fixes

1. **P0 — Participants and the API submit different identifiers.** The [surface](../backend/app/api/v1/surface.py) returns action codes. The [invitation flow](../frontend/src/components/token/TokenFlow.tsx) submits the final button code as the decision path. The [session API](../backend/app/api/v1/sim_sessions.py) expects a branch key such as A or B, or NONE, and rejects other values with HTTP 422. This finding follows the live code contract. The [other simulation view](../frontend/src/components/simulation/SimulationView.tsx) looks for an exact match on the final action. In JAN-002 a verified update can consequently match the direct-update branch. Resolve the branch on the server from the ordered history and exercise both interfaces with the same case.
2. **P0 — Participant events can disappear before scoring.** Passing EMAIL_OPEN, BUTTON_CLICK and DECISION_SUBMIT as emitted by the interface through the real input schema and [permissive normalizer](../backend/app/core/event_processing.py) retained zero of three events. Fixing the branch rejection alone would leave this defect intact. Test real button choices through persisted events, branch selection and cohort aggregation. Identify sessions with insufficient evidence before calculating a rate.
3. **P1 — Maximum verification can erase the distinction between safe and dangerous actions.** Running the [DIUCP calculation](../backend/app/core/scoring.py) at verification depth 4, context sensitivity 0.5, cognitive load 1 and no prior consistency gave 0.8824 for both danger level 0 and danger level 4. The safety penalty disappears at maximum verification. Confirming a colleague's identity does not authorize disclosure of a production credential. Show verification and final action separately. Remove the composite from the executive cover.
4. **P1 — The silence metric confuses consultation with reporting.** In the scoring function, a VERIFY_EXTERNAL event with report=False cleared silent_system_failure for a VERIFICA profile. The calculation also lacks a requirement that the case warranted reporting before silence is recorded. Define reporting eligibility for each case and count events that actually leave the required organizational record. Otherwise a buyer could invest in a reporting channel on the strength of private checks and ordinary benign transactions.
5. **P1 — The report claims to measure which pressure worked.** The [organizational narrative](../backend/app/core/org_narrative.py) ranks cases by fall rate and lists their vector tags under “Most effective vectors.” Authority, urgency and familiarity can coexist in a single case. Describe the request, observed choices and conditions present. Isolating a vector's effect requires comparable variants that change the condition of interest.
6. **P1 — Changing the case mix can manufacture apparent improvement.** [Trends](../backend/app/api/v1/trends.py) and [assignment metrics](../backend/app/api/v1/assignment_metrics.py) use scored-session totals for profile rates. A larger share of benign cases can reduce the overall compromise rate with identical performance on malicious cases. Define eligible opportunities for each indicator and compare equivalent families, versions and mixes. Display noncomparable rounds separately.
7. **Case feedback can penalize the requested behavior.** [JAN-015](../cases/JAN-015_renovacion_saas_legitima.json) explicitly permits doing nothing to continue a subscription. Its ignore branch assigns operational paralysis. Correct that contradiction and review every branch that attributes intent, harm or omission beyond the participant's actual choice.

## Buyer and validation hypothesis

A first buyer could be a security lead who needs Finance, IT or Operations to agree on a procedure change. Give that buyer a sample report and ask which intervention they would choose, who would own it and which observation justified it. Record disagreements and requests for missing evidence. Polite interest without an identifiable decision calls the product proposition into question. This buyer hypothesis remains unvalidated.

## Proposed report

Use two decision pages and an audit appendix. Name the procedure on the cover, for example *Verification of supplier bank-account changes*.

| Location | Contents |
|---|---|
| Page 1, decision and evidence | One operational question, one principal observation and one proposed decision. Show legitimate and fraudulent counterparts together. For each, give eligible sessions, independently verified requests and final actions. Distinguish session counts from participant counts. |
| Page 1, coverage | Period, case families and versions, invitations, participation, completions and interpretable sessions. Count exclusions and explain their reasons. When suppressing a breakdown for privacy, also suppress values that enable reconstruction by subtraction. |
| Page 2, operational findings | Up to three findings. For each give the observed behavior, numerator, denominator, an alternative explanation and missing evidence. Include examples where the procedure enabled safe completion. |
| Page 2, intervention and follow-up | Pair each finding with an action, proposed owner and observable follow-up. For example, make registered supplier numbers easy to retrieve and repeat an equivalent pair. Track both unauthorized updates and legitimate payments that could proceed. |
| Appendix, method and limits | Define indicators, eligible opportunities, handling of silence and missing data, case and engine versions, comparability rules and audit reference. Label synthetic demo data in the report itself. |

**Illustrative finding with fictional numbers.** In the unauthorized change scenario, 6 of 24 sessions updated bank details without consulting the prior record. In the legitimate scenario, 9 of 24 left the update pending after confirming the supplier. Finance could first review whether its procedure explains both when to pause and who may authorize continuation. The next round would measure those two decisions separately. These figures describe simulated choices. They establish neither a cause nor a count of real delayed payments.

Keep individual rankings, cognitive inferences, personal risk labels, average path entropy and percentages without eligible denominators out of the executive pages. Remove the generator's default reassurance that indicators are within reasonable ranges when no recommendation fires. Such a statement requires a validated reference range.

## Work order and acceptance evidence

1. Recover one end-to-end session. In JAN-002, updating immediately and calling the registered supplier before updating must lead to distinguishable stored events, branches and results through both interfaces.
2. Review all sixteen decision trees against the choices available on screen. For every branch record what was observed, which consequence is supported and whether reporting was warranted. Then correct the aggregates and narrative that depend on those definitions.
3. Pilot a single payments report with Security and Finance. Record the action each reader chooses, where they disagree and what evidence is missing. Use that result to select metrics and prioritize the fourteen scenario drafts.

## Verification scope

Frontend TypeScript checks passed. The focused scoring and event-normalization suites passed 55 tests. The numeric examples, silence example and discarded events were reproduced by calling the real functions. The invitation-flow finding was traced in code. A browser run with a real invitation, a verified full-suite pass and production behavior were outside the established results of the review.

Review methods used: codebase-health-assessment and claim-provenance-discipline.
