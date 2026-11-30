# Janus — design decisions

Decisions that shaped the product and are expensive to reverse. Each one
records what was chosen, what was rejected, and the condition under
which it should be reconsidered.

---

## 1. A floor on organisation size, enforced at signup

**Status:** decided 2026-11-30. The threshold itself is still open — see
"Open" below.

**Chosen:** Janus declines organisations below a minimum headcount, and
declines individual assignments whose cohort falls below a minimum, as a
condition of sale rather than a runtime degradation.

**Rejected:** relying solely on `cohort_min_size` (the existing
read-time guard, currently 5), which withholds metrics when a cohort is
too small but does not prevent a small organisation from buying the
product.

### Why the existing guard is not enough

`cohort_min_size` withholds `profile_distribution`,
`risk_tier_distribution`, `avg_diucp` and the rest when
`sessions_scored < cohort_min_size`, and the report carries no
`user_id` — the token is the identity. That is a real protection
**against a reader who does not know the participants.**

It is weak against a reader who does. Consider a cohort of exactly five,
which satisfies the guard:

```
profile_distribution: {"cautious": 4, "impulsive": 1}
```

The report names nobody. In a five-person team whose manager knows all
five, that `1` is attributable in seconds — the manager knows who was
rushed that week, who works late, who never answers email.

The failure is structural, not a bug in the guard: *k*-anonymity with
k=5 assumes an observer who cannot distinguish among the k. **The
anonymity set has to exceed the observer's ability to distinguish, and a
manager of a small team distinguishes perfectly.** No threshold chosen
for the aggregate can fix that; only a floor on the group itself can.

### The ethical framing, stated precisely

It is **not** Janus's responsibility to control what an organisation
does with a report it lawfully received, or to prevent reprisals against
its own employees. Claiming that responsibility would be dishonest —
there is no mechanism here that could deliver it.

What Janus can decide is **what it makes easy**. A report that is
trivially attributable in a small team makes profiling easy, and
profiling is the opposite of what this product is for: it exists to show
an organisation *where to invest*, not to rank or punish the people in
it. Declining those sales is therefore a design choice taken on ethical
grounds, not a compliance obligation and not a promise about outcomes.

That distinction matters commercially too. "We refuse this sale because
the report would be attributable" is a defensible position in front of a
buyer. "We guarantee no employee will be penalised" is not, and the
first buyer who tests it would be right to call it out.

### The commercial argument, which points the same way

Today a four-person organisation can register, pay, and receive
`privacy_hold=True` indefinitely. The product takes their money and
returns nothing it is able to show them. A floor at signup converts a
refund and a bad review into a declined sale with a reason.

### Open

- **The number.** Pending an updated market report (the existing one is
  several months old). It should be set from the distribution of real
  target customers, not picked for roundness.
- **The two thresholds must differ.** `cohort_min_size` is the per-report
  floor and stays where it is. The organisation floor is a different
  control against a different observer, and should be meaningfully
  higher.
- **The floor applies per cohort, not only per organisation.** A
  200-person company can create an assignment for a team of six. A check
  only at signup would not catch it, and that case carries exactly the
  attributability this decision exists to prevent.
- Not yet implemented. No `min_employees` or equivalent exists in
  `backend/` as of commit `26184eb`.

**Reopen if:** the product gains a mode whose output is genuinely
non-attributable at small n (calibrated-noise differential privacy, or a
report that reveals no distribution at all), or if the market data shows
the floor excludes the segment the product is actually for.

---

## 2. The report is generated through a provider API, not through MCP

**Status:** decided 2026-11-30.

**Chosen:** narration calls a provider API directly
(`backend/app/llm/backends.py`): Gemini, Claude, and — once added —
OpenAI. Backend selected by `JANUS_LLM_BACKEND`.

**Rejected:** generating the report through MCP. MCP exposes *tools* to
a model; it does not supply the model. Narration would still require a
provider API behind it, with an extra hop and no benefit.

**Not rejected, and worth revisiting separately:** exposing Janus *as* an
MCP server, so that a customer's assistant can request reports and
metrics. That is a consumption surface, not a generation path, and the
two should not be conflated. Deliberately out of scope for now.

**Reopen if:** a provider ships inference over MCP, or the consumption
surface becomes a requested feature.

---

## 3. The narrator cannot introduce a number the engine did not produce

**Status:** implemented (`backend/app/llm/audit.py`).

**Chosen:** every generated section is audited before delivery against
the context it was given. Invented numbers, forbidden words,
interpersonal comparisons and over-length output cause the prose to be
discarded and the deterministic context delivered instead. Fail-closed,
counted in `_stats`.

**Consequence worth stating:** any chart in the report must be fed by
the deterministic core, never by the narrator. This is a feature — a
chart sourced from `profile_distribution`, `risk_tier_distribution`,
`avg_diucp` or `silence_gap_rate` is verifiable against the database,
and a chart the model could influence would not be.

**Reopen if:** never, while the product's claim is that the report is
deterministic and the model only narrates it.
