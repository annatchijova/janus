# Research questions — before designing the report

The report is the product. Designing its format before knowing which
decisions it has to support would mean guessing, and a well-made report
that changes nothing is still a failure.

This document holds the questions to answer first. It is not a survey
script; it is the set of unknowns whose answers would change the design.

---

## 0. The filter

A question earns a place here only if **a different answer would change
the report**. If both answers lead to the same design, it is curiosity,
not research, and it belongs somewhere else.

Applied to every question below. Where a question survives only weakly,
it is marked.

---

## 1. Who is actually in the room

Three distinct people, often confused into one. The report probably has
to serve all three, and they want different things from it.

- **Who pays** — holds the budget line. Cares about renewal,
  defensibility, and what it lets them stop doing.
- **Who uses** — opens the report and acts on it. Cares about what to do
  on Monday.
- **Who can block** — legal, works council, data protection, sometimes
  the union. Cares only about what could go wrong.

Questions:

1. In the target segment, which function owns this budget: security,
   HR/L&D, compliance, risk, or the CEO directly?
2. Is the buyer the same person as the user? If not, what does the buyer
   need to see that the user does not care about, and vice versa?
3. Who can veto this purchase, and on what grounds? In which
   jurisdictions does a works council or employee representative have a
   formal say over measuring employees?
4. Does anyone in the chain have to defend this to an auditor, a
   regulator, a board, or a client? If yes, what format does *that*
   audience expect?

---

## 2. The decisions the report must support

This is the core of the research. Janus claims to show **where to
invest**. That only means something if we can name the investments.

5. What decisions does an organisation actually make after a
   security-behaviour assessment? Candidate list, to be confirmed or
   destroyed:
   - allocate training budget to a team, a role, or a topic
   - change a *process* rather than train people (e.g. require a second
     channel for payment changes)
   - change a *tool* (mail filtering, approval workflow)
   - change a *policy*
   - hire, or justify headcount
   - renew/cancel a vendor
   - report upward: board, insurer, client questionnaire, certification
6. For each decision that survives: **what evidence would be enough to
   make it, and what evidence would be dismissed?** This is the single
   most valuable answer in this document.
7. Which of those decisions currently get made on *no* evidence, or on
   evidence everyone privately knows is bad? Those are the openings.
8. What is the decision *cadence*? Annual budget cycle, quarterly
   review, incident-driven? The cadence determines whether the report is
   a one-off artifact or a recurring series, and whether trend data
   matters at all.
9. When a report says a team is weak, what actually happens next inside
   the organisation? Not what should happen — what does. (This also
   feeds [`DECISIONS.md`](DECISIONS.md) §1 on attributability.)

---

## 3. What they use today, and where it fails

Janus is not entering an empty market. The incumbent is phishing-click
training, and it is entrenched because it produces a number that is easy
to put on a slide.

10. What do they use now, what does it cost, and what does its report
    look like? Obtain **actual sample reports** — not marketing pages.
11. What do they do with the click rate? Is it believed, or is it
    theatre everyone tolerates because the auditor asks for it?
12. What does the incumbent report fail to answer that someone has
    complained about out loud?
13. Has anyone in the segment *stopped* using one of these tools? Why?
    Churn reasons are more honest than purchase reasons.
14. Is "we need a number for compliance" a requirement Janus has to
    satisfy, or a trap to avoid? If a certification scheme demands a
    completion percentage, a product that refuses to produce a score may
    be unbuyable regardless of being right.

> ⚠️ This question is uncomfortable and should not be skipped. Janus's
> whole thesis is that scoring people is the wrong frame. If the market
> buys *because* of the score, that is a finding, not an objection to
> argue with.

---

## 4. Constraints that could invalidate the design

15. In the target jurisdictions, what is legally required before
    measuring employee behaviour — consent, notification, works council
    agreement, DPIA?
16. What may the organisation legally *not* be shown? Some jurisdictions
    restrict individual-level performance data more than aggregate.
17. How long may this data be retained, and who must be able to delete
    it?
18. Do buyers require data residency? Janus currently holds no PII in
    its own database (identity lives in Clerk) — does that change the
    answer, and do buyers understand that distinction without help?
19. What does a corporate security review of a vendor like Janus ask
    for? SOC 2, pen test report, questionnaire? What is the cheapest
    credible answer at this stage?

---

## 5. Format questions, once the above are answered

These are deliberately last. They are cheap to change and worthless to
guess.

20. Who physically reads it, and for how long? A document read for three
    minutes by one person is a different artifact from one presented to
    a committee.
21. Is it a PDF, a live dashboard, a slide deck someone re-makes
    internally, or an export into their own BI tool? **What happens to
    it after it is delivered** is more informative than what it looks
    like on delivery.
22. One report per assignment, or a standing view that updates? (Note:
    [`DECISIONS.md`](DECISIONS.md) §1 flags that a continuously updating
    cohort view has its own disclosure problem.)
23. Does it need to be comparable — to the previous quarter, to an
    industry benchmark, to other teams? Each of those is a different and
    expensive commitment, and inter-team comparison collides directly
    with the product's stated position.
24. Where does the organisation want the recommendation to sit on the
    spectrum from "here is the data" to "do this specific thing"? Being
    too prescriptive invites disagreement about the prescription;
    being too descriptive gets ignored.
25. Bilingual is a requirement — but is it one report containing both
    languages, or two reports? Who in the buying organisation reads
    which?

---

## 6. What Janus already measures

Listed so the research does not ask for what exists, nor assume what
does not. All of it is produced deterministically today
(`core/org_metrics.py`, `api/v1/trends.py`, `api/v1/insights.py`).

**Per case:** `profile_distribution`, `avg_diucp`, `fall_rate`,
`over_reaction_rate`, `silence_gap_count`, `silence_gap_rate`.

**Per organisation / assignment:** `tokens_issued`, `tokens_redeemed`,
`tokens_completed`, `sessions_scored`, `profile_distribution`,
`risk_tier_distribution`, `verification_depth_distribution`,
`avg_diucp`, `avg_verification_depth`, `avg_action_safety`,
`avg_context_sensitivity`, `avg_path_entropy`,
`avg_time_to_first_action_ms`, `avg_time_to_decision_ms`,
`silence_gap_count`.

**Over time (`trends`):** `fall_rate`, `over_reaction_rate`,
`paralysis_rate`, `silence_gap_rate`, `avg_diucp`,
`avg_verification_depth`, per assignment with timestamps.

**The honest problem this creates:** that is a lot of numbers, and
nothing yet establishes which of them a buyer would act on. The research
above exists to cut this list down, not to extend it.

26. Which of these metrics, shown alone, would make someone do something
    different? Test by showing the raw number to a practitioner with no
    explanation and asking what they would do.
27. Which are interesting to us and useless to them? `avg_path_entropy`
    is the obvious candidate to interrogate: it is defensible
    analytically and may be unreadable to a buyer.
28. Is `over_reaction_rate` legible as a *cost*? The product's
    distinctive claim is that excessive suspicion is a failure mode too.
    If buyers cannot see over-reaction as a problem worth money, that
    claim does not survive contact and the report has to carry the
    argument itself.

---

## 7. How to answer this without a budget

Ordered by cost. The first is worth more than everything below it.

- **Six to eight conversations** with people who hold this budget, 30
  minutes each, no demo. Ask about the last decision they made in this
  area and what they based it on. Do not describe Janus until the end,
  and do not argue with the answers.
- **Sample reports from incumbents**, obtained by asking a contact
  rather than filling in a lead form.
- **Job postings** for security-awareness roles in the target segment:
  the responsibilities section states what the organisation thinks the
  job is.
- **Public procurement and RFP documents**, where the requirements are
  written down literally.
- **Regulatory and certification texts** that name what must be
  measured and reported.
- **Existing market report** — needs locating and updating; it is
  several months old. It is also the input for the pending threshold in
  [`DECISIONS.md`](DECISIONS.md) §1.

---

## 8. What would change course

Written in advance so the answers cannot be rationalised afterwards.

- If the segment buys **primarily** to satisfy a compliance checkbox
  that requires a per-person completion score, then Janus's refusal to
  score individuals is a positioning problem, not a differentiator, and
  the go-to-market has to change — not the principle.
- If decisions are made exclusively at annual budget cycles, a
  per-assignment report is the wrong unit and the product should be
  built around a yearly artifact.
- If no one can name a decision they would make differently given this
  data, the problem is not the report format. It is that the product
  measures something real that nobody is organised to act on, and the
  next question becomes who *would* be.
