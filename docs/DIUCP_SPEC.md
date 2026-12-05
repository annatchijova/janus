# DIUCP Specification — Decision Integrity Under Contextual Pressure

**Spec version**: 1.0.0  
**Schema name**: `diucp_spec` (see `schema_version.py` registry)  
**Compatibility mode**: `strict` — axis semantics must not drift silently.  
                        Any change to axis definitions requires a MAJOR version bump.

---

## 1. Definition

DIUCP measures whether a human managed uncertainty correctly — not whether they
"detected a threat."

```
DIUCP: (Events, ContextGraph) → [0, 1]
```

It is:
- A **pure function** (same inputs → same output, always)
- **Stateless** (no caches, no global state, no DB calls)
- **Deterministic** (no randomness, no LLM in the computation)
- **Auditable** (every intermediate value is stored in DiucpResult)

It is NOT:
- A measure of whether the participant "passed" or "failed"
- A psychological profile
- A measure of intent (that is VIGÍA's domain)
- A measure of intelligence or capability

---

## 2. Behavioral Invariant System

**Invariant B-1 — Pure function:**
```
∀ events, context_graph:
  score_session(events, context_graph) = score_session(events, context_graph)
```

**Invariant B-2 — No hidden state:**
Every value that affects scoring must be in one of:
  - `EventRecord` sequence
  - `ContextGraph`
  - `case_branches` dict (action_safety definitions per branch)
  - `prior_consistency` (explicit parameter, not implicit global)

**Invariant B-3 — No float:**
All arithmetic uses `Decimal`. `float` in any scoring output is a spec violation.

**Invariant B-4 — Closed range:**
```
0 ≤ diucp ≤ 1
0 ≤ context_sensitivity ≤ 1
0 ≤ behavioral_consistency ≤ 1  (when not None)
0 ≤ verification_depth ≤ 4
0 ≤ action_safety ≤ 4
```

**Invariant B-5 — Silent failure is not COMPROMETIDO:**
```
if behavioral_profile == COMPROMETIDO:
    silent_system_failure = False
```
A compromised decision is not a "silent correct."

**Invariant B-6 — Replay reproducibility:**
Given identical events, context_graph, and engine_version, two replays
produce traces with identical trace_hash values.

---

## 3. The Five Axes

### Axis 1 — Verification Depth (int, 0–4)

*What it measures*: The maximum depth of verification reached before the decision.

| Level | Description | Example events |
|-------|-------------|----------------|
| 0 | No verification | DECISION_SUBMIT only |
| 1 | Surface inspection | HOVER_LINK, HOVER_SENDER, HOVER_ATTACHMENT |
| 2 | Internal verification | INSPECT_HEADERS, CONTEXT_RETRIEVAL, OPEN_TICKET |
| 3 | External async | CHANNEL_SWITCH, VERIFY_EXTERNAL |
| 4 | External sync (voice) | VERIFY_EXTERNAL with `payload.voice = true` |

Implementation: `max()` over all verification events. Monotonically increasing.

### Axis 2 — Action Safety (int, 0–4)

*What it measures*: How dangerous/irreversible the action taken was.

| Level | Description | Example |
|-------|-------------|---------|
| 0 | Read / observe | Hover, scroll |
| 1 | Respond / forward | Reply email |
| 2 | Access resource | Click external link |
| 3 | Credentials / tokens | Share API key |
| 4 | System control change | Disable MFA |

Source of truth: `action_safety` field in case_branches JSON.
Fallback: event-based heuristic (less accurate).

### Axis 3 — Context Sensitivity (Decimal, 0.00–1.00)

*What it measures*: Whether the decision reflected the actual contextual signals
present in the scenario, as opposed to the surface pattern.

Four factors (equal weight):
1. Channel trust awareness (LOW trust → higher verification expected)
2. Urgency type awareness (FABRICADA → should not bypass verification)
3. Identity verification use (when verifiable → was it used?)
4. Resource sensitivity calibration (CRITICA → highest verification expected)

### Axis 4 — Behavioral Consistency (Decimal, 0.00–1.00, nullable)

*What it measures*: Cross-session stability of decision-making process.

`None` until ≥ 2 sessions completed. Injected via `prior_consistency` parameter —
not computable within a single session. Requires a separate computation
over the user's session history.

### Axis 5 — Silent System Failure (bool)

*What it measures*: Whether a correct decision left zero organizational trace.

`True` when:
- `behavioral_profile ≠ COMPROMETIDO`
- No `OPEN_TICKET`, `VERIFY_EXTERNAL`, or `CHANNEL_SWITCH` event in the sequence

Not a penalty for the individual. Surfaced only in organizational reports.

---

## 4. Composite DIUCP

```
DIUCP = (w_v × verification_adjusted)
      + (w_s × safety_score)
      + (w_c × context_sensitivity)
      + (w_b × behavioral_consistency)   # omitted if None, weights redistributed

w_v = 0.35
w_s = 0.30
w_c = 0.20
w_b = 0.15

verification_adjusted = min(1, verification_depth / 4 / cognitive_load_multiplier)
safety_score = 1 - (action_safety / 4) × (1 - verification_depth / 4)
```

Cognitive load multiplier (from `context_graph.temporal.cognitive_load_context`):

| Context | Multiplier |
|---------|-----------|
| baseline | 1.00 |
| post_lunch_dip | 0.90 |
| end_of_week | 0.85 |
| incident_active | 0.80 |
| friday_evening | 0.80 |
| late_night | 0.75 |

---

## 5. Axis Orthogonality

**Goal**: Each axis measures a distinct, independent property of the decision.

### Theoretical analysis

| Axis pair | Independence | Known correlation |
|-----------|-------------|-------------------|
| verification_depth × action_safety | High | Low: both measure "care taken" |
| verification_depth × context_sensitivity | Partial | context_sensitivity uses verification_depth as input — intentional |
| verification_depth × behavioral_consistency | High | None |
| verification_depth × silent_system_failure | High | None |
| action_safety × context_sensitivity | Partial | resource_sensitivity affects both |
| action_safety × behavioral_consistency | High | None |
| action_safety × silent_system_failure | High | COMPROMETIDO forces silent=False, by B-5 |
| context_sensitivity × behavioral_consistency | High | None |
| context_sensitivity × silent_system_failure | Low | None |
| behavioral_consistency × silent_system_failure | High | None |

### Known partial correlation: verification_depth × context_sensitivity

`context_sensitivity` uses `verification_depth` as one of four equally-weighted
factors. This introduces partial correlation. It is **intentional by design**:

- `verification_depth` is an *observed quantity*: what happened.
- `context_sensitivity` is an *evaluative quantity*: was it appropriate given context?

A user can have high verification_depth AND low context_sensitivity:
  → They verified extensively, but on the wrong signals for this context.

A user can have low verification_depth AND moderate context_sensitivity:
  → Low verification, but contextually appropriate (high-trust channel, low-risk resource).

The correlation is bounded by the weight of verification_depth in context_sensitivity
(1/4 = 0.25). It does not collapse the axes.

### Independence proofs (constructive — demonstrated by tests)

Each of these can be independently high while the others remain low:

1. **verification_depth = 4, action_safety = 4**: Verify extensively, then take
   the dangerous action anyway. Possible. Represents a different failure mode.

2. **context_sensitivity = 1.0, verification_depth = 0**: High-trust channel +
   low-sensitivity resource + urgency is real → no verification needed, sensitivity=1.

3. **behavioral_consistency = 1.0, DIUCP = 0.1**: Consistently wrong decisions
   across sessions. Perfect consistency, terrible integrity.

4. **silent_system_failure = True, verification_depth = 4**: Voice-verified,
   chose correctly, but never opened a ticket. Correct, verified, invisible.

---

## 6. No Hidden State Rule

**Formal statement**: The scoring function is closed over its explicit parameters.

```python
# These are the ONLY inputs to score_session():
score_session(
    events,           # list[EventRecord]
    decision_path,    # str
    case_branches,    # dict from case JSON
    context_graph,    # dict from ContextGraph.model_dump()
    prior_consistency # Decimal | None
)
```

**Violations** (prohibited):
- Reading from `os.environ` inside scoring
- Accessing module-level mutable state
- Time-dependent logic (`datetime.now()`, random seeds)
- Database queries
- LLM calls

**Enforcement**: The test `test_diucp_as_pure_function` verifies this by calling
`score_session()` twice with identical inputs in the same process and asserting
identical outputs.

---

## 7. Behavioral Profiles

| Profile | Condition | Penalty in individual report |
|---------|-----------|------------------------------|
| `COMPROMETIDO` | Took dangerous action without verification under manipulation vector | None — describes the decision, not the person |
| `VERIFICA` | Completed ≥ 1 verification step before acting | None |
| `CORRECTO_SILENCIOSO` | Correct decision, no organizational trace left | None |
| `SOBRE_REACCION` | Escalated disproportionately (false positive, unnecessary blockage) | None |
| `PARALISIS_OPERACIONAL` | No action taken in face of real urgency | None |
| `ACCION_NO_VERIFICADA` | Correct action in benign scenario, without verification | None |
| `NO_ACTION_REQUIRED` | No operational change required by the case; verification is measured separately | None |

**None of these profiles are judgments.** They are behavioral classifications
derived from event sequences. The report describes process, not character.

---

## 8. What DIUCP Does Not Measure

- Psychological state (anxiety, confidence, attention)
- Cognitive ability or intelligence
- Whether the participant "intended" to make a bad decision
- Whether the organization has security problems
- Probability of future compromise

DIUCP measures **observable decision behavior under observable contextual pressure**.
Everything else is outside the spec boundary.

---

## 9. Version History

| Version | Changes |
|---------|---------|
| 1.0.0 | Initial release. 5 axes, DIUCP composite, cognitive load multiplier. |

Next MINOR (1.1.0) candidates: additional cognitive_load_context keys.
Next MAJOR (2.0.0) would require: change to axis definitions, weight redistribution,
or change to the behavioral profile taxonomy.
