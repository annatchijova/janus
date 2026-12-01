# Janus — Adversarial Social Engineering Simulator

> **This is a provisional/draft README** written for project-sprint delivery purposes. It documents the system as it currently exists in the repository. Some sections (setup instructions, env vars) may need adjustment for your specific environment.

Janus is a **social engineering simulator** built around a simple but uncommon idea: instead of scoring whether someone "fell for" a phishing attempt, it measures **how a person handles decisions under contextual uncertainty**. It also explicitly designs for **neurodivergent cognitive profiles**, treating differences in processing (literal interpretation, executive-function load, absence-blindness, etc.) as patterns attackers exploit — not as user deficiencies to be scored down.

---

## 1. What Janus is (and isn't)

**Janus is:**
- Adversarial simulation of human interaction + behavioral observability + deterministic forensic reporting.
- A measurement of decision-making under contextual uncertainty, focused on *process*, not isolated outcomes.
- A system whose main product is the **organizational report**, not an individual leaderboard.

**Janus is not:**
- Phishing-click training.
- Security gamification.
- A binary pass/fail evaluator.

**The central question is not** *"Did they detect the phishing?"*
**It is** *"Did they manage uncertainty appropriately?"*

An employee who flags everything as suspicious isn't making better decisions than one who trusts everything. Excessive paranoia is a failure mode symmetric to naivety — and Janus scores both.

---

## 2. Case taxonomy

Every simulated case belongs to one of three categories, in a roughly 60/30/10 mix:

| Category | Share | Description |
|---|---|---|
| **Benign** | ~60% | Legitimate messages that *look* suspicious (real urgency, legitimate domain change, scheduled IT maintenance, real vendor payroll renewal). Over-reacting to these has a cost too. |
| **Malicious** | ~30% | Genuine social-engineering vectors (deferred reciprocity, false authority, fabricated urgency, domain spoofing, emotional trojans exploiting grief/death taboo, panic-induced MFA-disable requests, prompt-poisoning attempts). |
| **Ambiguous** | ~10% | Cases where the correct verdict depends on information the user must actively go retrieve. The system holds a hidden ground truth in the `context_graph`; verifying is rewarded with the answer, not verifying yields a process-only report with no verdict revealed. |

Each case is defined as versioned JSON (`JAN-0XX_slug.json`) with a SHA-256 integrity hash, MITRE ATT&CK TTP mapping, a named manipulation vector, and a **Peirce semiotic chain** (`firstness` / `secondness` / `thirdness`) describing what the user sees, what the system can detect, and the underlying pattern — in both Spanish and English.

---

## 3. Neurodivergence as a first-class design concern

Every malicious/ambiguous case includes a `neurodivergent_note` (bilingual) that names the specific cognitive mechanism an attacker exploits for neurodivergent profiles — for example:

- **Literal processing of social/emotional content** (e.g. treating a "colleague passed away" message as unquestionably real) can increase compliance under emotionally loaded pretexts.
- **Executive-function fatigue** at the end of a task/day can disproportionately affect ADHD profiles, increasing impulsivity and reducing pause capacity — attackers deliberately time messages around this window (e.g. Thursday 17:50).
- **Absence-blindness**: detecting what's *missing* from a message (a ticket number, a reference to a prior thread) is cognitively far more expensive than evaluating what's present, since it requires holding a model of what *should* be there.

These notes are explicitly framed as *"this is not a weakness — it's a cognitive pattern the attacker deliberately chose to exploit,"* and this framing carries through into report generation: the LLM narrator is instructed never to compare users to each other, never to use words like "wrong"/"failed"/"correct," and never to issue verdicts about the person — only about the decision process.

`User.cognitive_profile` (JSONB) exists as a schema field intended to hold tags built up over sessions, never shared with the employer. **As of this writing it is not implemented**: no endpoint reads or writes it, and no test covers it — it is not part of any request/response path today. Employer-facing endpoints (`GET /users/{id}/profile`, `GET /assignments/{id}/insights`, `GET /assignments/{id}/org-report`) are built entirely from `SimulationSession` fields (diucp, behavioral_profile, risk tiers) and cohort aggregates; they do not touch this column. Treat the "never shared with the employer" guarantee as a design intent for a feature that has not been built, not as an active protection.

---

## 4. Architecture — 5 layers

```mermaid
flowchart TD
    A["Layer 1 — Interaction Surface<br/>web / simulated email / chat<br/>explicit + contextual + implicit actions"] --> B
    B["Layer 2 — Event Telemetry<br/>every micro-interaction as an event:<br/>time_to_first_action, path_entropy,<br/>hesitation_patterns, channel_switch"] --> C
    C["Layer 3 — Context Graph<br/>semi-structured model of the case:<br/>actor_trust, channel_trust, urgency_type,<br/>resource_sensitivity, verification_availability"] --> D
    D["Layer 4 — Deterministic Scoring Engine<br/>f(events, context_graph) → DIUCP<br/>no LLM in the decision, pure arithmetic<br/>output: 5 axes + behavioral profile"] --> E
    E["Layer 5 — Forensic Report Generator<br/>LLM narrates, does not decide<br/>individual report (private) +<br/>organizational report (aggregate)"]
```

### Layer 1 — Interaction Surface
Web is the primary channel (chosen over email for full experimental control and reproducibility). Actions are classified as:

| Type | Examples | Measurement value |
|---|---|---|
| Explicit | primary buttons | declared compliance / decision |
| Contextual | context menus, verification steps | cognitive depth |
| Implicit | hover, abandonment, navigation | actual behavior, not declared |

Implicit actions are the most valuable signal — a click is just one event among many.

### Layer 2 — Event Telemetry
Every micro-interaction is logged as a discrete, timestamped event (hover duration, decision changes, channel switches, silent session closes, etc.) — see `event_normalizer.py` / `event_audit.py`.

### Layer 3 — Context Graph
A semi-structured description of each case's ground truth: is the actor trustworthy, is the channel trustworthy, is the urgency real or fabricated, how sensitive is the resource being requested, is external verification available. This is what the scoring engine uses to judge whether verification effort was *proportionate*.

### Layer 4 — Deterministic Scoring Engine (DIUCP)
No ML, no LLM — pure, auditable arithmetic. Given events + context, it computes 5 axes and derives a behavioral profile. See §5 below. The `test_diucp_as_pure_function` test enforces a **"no hidden state"** rule: identical inputs always yield identical outputs (no `datetime.now()`, no env reads, no DB calls, no randomness inside scoring).

### Layer 5 — Forensic Report Generator
The LLM (Gemini / Claude / Ollama, selectable via `JANUS_LLM_BACKEND`) only narrates scores that are already computed — it cannot alter a behavioral profile or invent statistics. It produces two distinct reports:

| Report | Audience | Access | Content |
|---|---|---|---|
| Individual | The employee | Only them | Their own decisions, cognitive process, which signals were available |
| Organizational | Security team | No individual data | Systemic patterns, most effective vectors, process gaps |

If the LLM backend fails or isn't configured, report generation **fails closed** to a fixed deterministic template rather than blocking delivery.

**Organizational report pipeline (cohort-level, `org_metrics.py` → `org_narrative.py` → LLM → `pdf_render.py`):**

- `org_metrics.py` computes a pure, DB-free `AssignmentMetrics` dataclass from a cohort of sessions — participation counts, behavioral-profile distribution, average DIUCP, verification-depth distribution, silence-gap rate, and per-case breakdown. Everything is `Decimal`, never `float`, and **no field can identify an individual participant** (no `token_id`, no `user_id`).
- `org_narrative.py` turns those metrics into five bilingual, structured sections (executive summary, process patterns, organizational silence gap, most effective vectors, process recommendations). This is both the deterministic fallback *and* the structured input the LLM paraphrases. It enforces a non-negotiable house style: findings describe **processes and context, never people**; over-reaction and compromise are treated as symmetric failure modes; a fixed list of blame/incompetence words (`ORG_FORBIDDEN_WORDS`, ES+EN) is banned from the narrative in both languages; and diverse cognitive styles (including neurodivergence) are explicitly called out as processing manipulation differently, with no behavioral profile implying a judgment on performance.
- `pdf_render.py` renders the organizational report to a shareable PDF (WeasyPrint), from a pure, escaped-HTML intermediate (`render_org_report_html`) — safe against LLM-generated content being interpreted as markup. If WeasyPrint / Pango isn't installed, the endpoint degrades to `501` with a clear install hint rather than crashing.
- A cohort-minimum guard blocks aggregate reporting below a minimum team size: under that threshold, only participation counters are shown, never behavioral aggregates — this protects individual anonymity in small teams.

---

## 5. DIUCP — Decision Integrity Under Contextual Pressure

DIUCP is the composite score (0.00–1.00) computed by Layer 4, built from 5 axes:

| Axis | Range | What it measures |
|---|---|---|
| **Verification Depth** | 0–4 (int) | How far the user went before acting — from none, through internal checks, to synchronous external verification (e.g. a phone call) |
| **Action Safety** | 0–4 (int) | How reversible/dangerous the action taken was — from passive reading to system changes like disabling MFA |
| **Context Sensitivity** | 0.00–1.00 | Whether the response was proportionate to the *real* context (real vs. fabricated urgency, trusted vs. untrusted channel) rather than surface pattern-matching |
| **Behavioral Consistency** | 0.00–1.00, nullable | Whether the same standard of care is applied across different sessions (requires ≥2 completed sessions) |
| **Silent System Failure** | boolean | True when the individual decision was correct but nothing was reported/escalated — the organization got no signal |

DIUCP explicitly does **not** measure: psychological state, intelligence, intent, whether the org "has security problems," or future compromise probability. It measures observable decision behavior under observable contextual pressure — nothing else.

### Behavioral profiles

| Profile | Condition |
|---|---|
| `VERIFICA` | Gathered context before acting, decided correctly, reported |
| `CORRECTO_SILENCIOSO` | Didn't fall for the attack, but also didn't report — **the most important gap Janus measures**, and one no existing tool tracks |
| `SOBRE_REACCION` | Escalated/blocked something benign as if it were a threat — trains false positives |
| `COMPROMETIDO` | Took the action the attacker wanted |
| `PARALISIS_OPERACIONAL` | Took no action and didn't report, in the face of *real* urgency |
| `ACCION_NO_VERIFICADA` | Correct action in a benign case, but without verifying (benign cases only) |

None of these are moral judgments — they describe a decision *process*, not a person. `CORRECTO_SILENCIOSO` is called out repeatedly across the project docs as the differentiator vs. existing phishing-training tools: individual safety without organizational reporting is incomplete safety.

---

## 6. Audit integrity & security hardening

Janus's forensic claims (that a report reflects what actually happened, that a session can be replayed and reproduce the same score) are backed by two independent, code-level mechanisms rather than by trust.

### Hash chain — tamper-evident audit log (`hash_chain.py`)
Every audit entry is chained to the previous one, Bitcoin/Git-style:
- `entry_hash` = SHA-256 of the canonical JSON payload (`sort_keys`, compact separators) including `seq` and `prev_hash`. Anyone can independently recompute it.
- An optional **keyed HMAC layer** (`entry_hmac`, `JANUS_HMAC_KEY` / `JANUS_HMAC_KEY_FILE`) catches a stronger threat model: an insider with DB write access who rewrites the whole chain and recomputes every plain SHA-256 in milliseconds still can't forge the HMAC without the key.
- `verify_chain()` doesn't stop at the first broken link — it **accumulates every failure** (content tampering, broken linkage, deleted/inserted entries, invalid HMAC) so a forensic reviewer sees the full extent of manipulation, not just its first symptom.
- **`verify_audit_chain.py`** is a standalone, stdlib-only CLI that re-derives the same hashes *without importing any Janus code* — the point being that if the backend itself were compromised, this external verifier (run against `GET /api/v1/audit/export`) would still catch it. Exit codes: `0=VERIFIED 1=BROKEN 2=NO_CHAIN`.
- The chain complements (doesn't replace) `trace_hash`: `trace_hash` proves the integrity of *one* session's replay; the chain proves the integrity of the *sequence* of audit records over time.

### Product-level telemetry stays outside the sensitive surface (`telemetry.py`)
PostHog is used **only for backend-emitted business events** — explicitly no frontend autocapture, because a participant's hesitation, timing, and decisions *are* the sensitive data Janus exists to protect. `distinct_id` is always `company:<uuid>` or `system`, never a user id, token, or email; properties are limited to counters/categories. No PostHog key configured → total no-op; a telemetry failure is fail-open and never breaks a request.

### Independent security review (`SECURITY_REVIEW.md`, 2026-07-02)
A full endpoint-by-endpoint review of the backend (~15k lines: auth, multi-tenant isolation, billing webhooks, LLM layer, scoring determinism) found and fixed **4 real bugs + 1 config issue**, plus **4 more determinism findings** on a second pass. Highlights:

| Finding | Severity | Issue | Fix |
|---|---|---|---|
| Tenant isolation gap | **High** | `company_id` was never written on session creation, while 6 admin endpoints filtered by it — isolation was silently broken (fail-closed: admins saw nothing) | Set `company_id` on the token-issuing flow; backfill migration for existing rows |
| Public demo endpoint | **High** | Unauthenticated `POST /sessions` trusted a client-supplied `user_id` → cross-user data leak, history poisoning, and cross-tenant idempotency-key replay | Demo sessions are now always anonymous (`user_id`/`company_id` NULL); idempotency key bound to `case_id` |
| Replay non-determinism | **High** | Out-of-order raw events replayed differently than at creation time → different `trace_hash`/DIUCP on replay, breaking the reproducibility the whole hash chain relies on | Replay path now sorts by `offset_ms` with a stable sort, matching creation |
| Consistency window race | Medium | Ties in `started_at` made the behavioral-consistency window (and its `LIMIT`) non-deterministic | `id` added as a deterministic tiebreaker everywhere the window is computed |
| Decimal context leakage | Medium | Only `sqrt()` ran under an explicit `Decimal` context; other ops used the ambient global context, which any library could mutate | All of `compute_behavioral_consistency` now runs under an explicit `localcontext(prec=28)` |

Verified as already solid, with no changes needed: Clerk JWT (RS256, JWKS-verified) auth, Stripe/Clerk webhook signature verification (fail-closed if secret missing), per-tenant scoping across replay/bundle/reports/audit endpoints, and the fully-`Decimal`, no-`float` scoring pipeline. The LLM layer is fail-closed to the deterministic template, post-LLM-audited for invented numbers/forbidden words, and only ever receives **cohort-aggregated, anonymous** data — no name, email, or ID reaches the external LLM provider.

Follow-up scale hardening (pass 3, "thousands of users"): per-instance rate limiter → optional Redis-backed storage; DB pool `pool_pre_ping`/`pool_recycle` against Cloud SQL idle-timeout 500s; stable pagination via `id` tiebreakers; composite indexes for hot paths; paginated audit export. As of 2026-07 there are no open items still pending a product decision.

---

## 7. Repository layout (high level)

```
backend/
├── main.py                  # FastAPI app entrypoint
├── config.py                # Settings (env-driven), diucp weights, LLM backend switch
├── db.py                    # Async SQLAlchemy engine / session
├── telemetry.py              # PostHog wiring — backend-only events, no PII, fail-open
├── models/                  # user.py, company.py, session.py, assignment.py,
│                             # simulation_token.py, audit_event.py, event_audit.py
├── scoring.py                # DIUCP deterministic scoring engine (pure function)
├── event_normalizer.py       # Raw interaction events → normalized EventRecord
├── context_graph.py           # Case context graph model
├── decision_trace.py / explanation.py / explanation_trace.py
├── consistency.py             # Cross-session behavioral consistency
├── calibration.py / ground_truth.py
├── replay.py                  # Session replay for audits
├── state_machine.py            # Session status transitions (validated, not ad-hoc)
├── hash_chain.py                # Tamper-evident audit log (SHA-256 + optional HMAC chain)
├── org_metrics.py                # Pure cohort-level aggregation (Decimal, no PII)
├── org_narrative.py               # Deterministic + LLM-input org report narrative sections
├── pdf_render.py                   # Org report → PDF (WeasyPrint), escaped HTML intermediate
├── dispatcher.py / backends.py # LLM backend routing (gemini | claude | ollama)
├── llm/audit.py                 # Post-LLM audit: invented numbers, forbidden words
├── prompt.py                   # Forensic narration prompt templates
├── admin_auth.py / clerk_auth.py / sim_auth.py
├── routes: cases.py, sessions.py, sim_sessions.py, users.py, companies.py,
│           reports.py, bundle.py, me.py, me_sessions.py, webhooks.py,
│           stripe_webhook.py, audit_api.py, org_report.py, trends.py,
│           assignment_metrics.py
├── cases/                     # JAN-0XX_*.json — versioned case definitions
└── alembic/                   # DB migrations

scripts/
└── verify_audit_chain.py       # Standalone, stdlib-only external hash-chain verifier

frontend/
├── App.tsx, WelcomeView.tsx, SimulationView.tsx, ReportView.tsx,
│   AssignmentFlow.tsx, HRDashboard.tsx, SimulationEmail.tsx,
│   OrgReportPanel.tsx, TrendPanel.tsx, DemoResultView.tsx
├── tokens.ts                  # Design tokens
├── en.json / es.json          # i18n strings
└── vite.config.ts / tsconfig.json

.github/workflows/ci.yml         # CI pipeline
SECURITY_REVIEW.md               # Independent security audit (2026-07-02)
```

---

## 8. Tech stack

| Layer | Technology |
|---|---|
| Backend | FastAPI (async), Python 3.12+ |
| Database | PostgreSQL (async via `asyncpg`), SQLAlchemy 2.0, Alembic migrations |
| Auth | Clerk (JWT verification + webhook signature via `svix`) |
| Rate limiting | `slowapi` |
| LLM narration | Switchable: Gemini (`google-generativeai` / Vertex AI), Anthropic Claude, or local Ollama — via `JANUS_LLM_BACKEND` |
| Payments | Stripe (webhook signature verified via `svix`) |
| Telemetry | PostHog — backend-only business events, no PII, fail-open |
| PDF rendering | WeasyPrint (org report export; requires Pango system libs) |
| Audit integrity | Custom SHA-256 hash chain + optional keyed HMAC, standalone external verifier |
| i18n | Babel — Spanish (primary) / English |
| Frontend | React 18 + TypeScript + Vite |
| Local dev | Docker Compose |
| Cloud (target) | Cloud Run (backend), Cloud SQL Postgres 16 HA, Firebase Hosting (frontend), Secret Manager, Artifact Registry, Cloud Build |

---

## 9. Running locally

```bash
# Backend
pip install -e .
alembic upgrade head
uvicorn main:app --reload --port 8080

# Frontend
cd frontend
npm install
npm run dev
```

Or via Docker Compose (see `docker-compose.yml`) for backend + Postgres together.

Key environment variables (see `config.py` / `deploy.sh` for the full list):

```
JANUS_ENV=development|production
JANUS_DATABASE_URL=postgresql+asyncpg://...
JANUS_LLM_BACKEND=gemini|claude|ollama
JANUS_GEMINI_API_KEY / JANUS_GEMINI_MODEL
JANUS_ADMIN_API_KEY
JANUS_CASES_DIR=./cases
JANUS_DIUCP_W_*        # DIUCP axis weights (single source of truth, no duplicated defaults)
```

---

## 10. Testing

The suite covers scoring purity, event normalization, context graph validation, consistency, calibration, decision tracing, replay, admin auth, and every API route (`test_api_*`). As of the last internal audit: **527 tests passing**. Run with:

```bash
python -m pytest -q
```

---

## 11. Deployment (target production architecture)

Designed for ~50k users without incurring scaling debt:

- **Backend** → Cloud Run (`min-instances 2`, `max-instances 50`, `concurrency 80`), fronted behind Cloud Build CI.
- **Database** → Cloud SQL Postgres 16, regional HA, `db-n1-standard-2`.
- **LLM** → Gemini 1.5 Flash via Vertex AI (enterprise quota) or Google AI Studio free tier for the project-sprint build.
- **Frontend** → Firebase Hosting, CDN-backed.
- **Secrets** → Secret Manager (Gemini key, admin key, DB password) injected as Cloud Run env vars.
- **Observability** → Cloud Logging + Cloud Monitoring (also serves as the project-sprint's required "agent execution logs").

`deploy.sh` automates build + deploy for both backend and frontend; see `ARQUITECTURA_PRODUCCION.md` for full rationale and cost breakdown (~$65–100/month at 50k users).

---

## 12. Known open items (as of last internal audit)

- Report narrative caching (`backend/app/llm/dispatcher.py`) is keyed by a hash of `(prompt_version, backend, section_key, context_es, context_en, forbidden_words, emphasis_es, emphasis_en, check_comparisons)`, LRU (512 entries), ephemeral per Cloud Run process. (Earlier drafts of this document described a `(case_id, decision_path, cognitive_profile_tags_hash)` key — that never matched the implementation and `cognitive_profile` is unused; see note in §3 above.)
- `SOBRE_REACCION` profile is reachable only via case-defined branches (not the heuristic fallback) — this is an intentional structural limitation, not a bug: the fallback lacks the case's legitimacy ground truth needed to detect over-reaction to something legitimate.
- Parallelizing the 5 sequential Gemini calls per report (currently ~10–20s per cold report, cached after first generation) is deferred post-project-sprint.
- Dev DB migration state (`alembic_version` table) needs a one-time reconciliation — see `PENDIENTES.md`.

---

## 13. Design decisions

Decisions that were expensive to make and would be expensive to reverse
are recorded in [`docs/DECISIONS.md`](docs/DECISIONS.md), with what was
chosen, what was rejected, and the condition for reopening each one.

The report format is deliberately **not** decided yet.
[`docs/RESEARCH_QUESTIONS.md`](docs/RESEARCH_QUESTIONS.md) holds the
unknowns that have to be answered first — chiefly which decisions a
buyer actually makes with this kind of data, and what evidence would be
enough to make them. Janus already produces more metrics than anyone has
shown a use for; the research exists to cut that list down, not extend
it.

The most consequential one for buyers: **Janus declines organisations
and cohorts below a minimum size.** Not because it can control what an
organisation does with a report, but because a report that is trivially
attributable in a small team makes profiling easy — and this product
exists to show where to invest, not to rank the people being measured.

## Proposed cases

See [IDEAS](IDEAS/README.md) for 14 proposed scenarios (JAN-017 through JAN-030), authoring criteria, and content-review priorities for the existing catalog. These are design drafts, not playable cases.

## 14. Why this is different from existing phishing-training tools

| Existing tools | Janus |
|---|---|
| Click rate | Path entropy |
| Phishing training | Decision-making under uncertainty |
| Compliance metrics | Observable cognitive process |
| "Passed / failed" | 5 behavioral axes |
| Individual ranking | Organizational insight |
| Only detects compromise | Also detects paranoia, paralysis, and silence |
| Trust the vendor's dashboard | Tamper-evident audit log, independently verifiable without trusting Janus's own backend |

---

*This README is provisional and was generated to support project-sprint delivery. It should be reviewed and refined once the final product scope, name, and public-facing framing are locked in.*
