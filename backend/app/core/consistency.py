"""
Behavioral Consistency — cross-session scoring.

WHAT THIS COMPUTES
==================
behavioral_consistency is Axis 4 of DIUCP. It measures whether a participant's
decision quality is stable across sessions, or whether it varies widely.

  High consistency (→ 1.00): DIUCP scores cluster tightly around a stable value.
      This is informative regardless of the mean — a consistently low scorer
      is predictable; a consistently high scorer is reliably resilient.
  Low consistency (→ 0.00): DIUCP scores spread widely across sessions.
      The participant's behavior under social engineering pressure varies,
      making their response to future threats harder to predict.

WHY CLIENT-SUPPLIED PRIOR IS A TRUST BOUNDARY VIOLATION
=========================================================
Before Fase 4-A.3, `prior_consistency` was accepted from the client in the
session creation request. This meant the client self-reported their own
behavioral history — a trust boundary violation.

With Fase 4-A.3, behavioral_consistency is computed exclusively from the
DB-stored scores of the user's prior scored sessions. The client cannot
influence this value.

FORMULA
=======
Given N prior DIUCP scores (at least 2 required):

  consistency = 1 - min(1, std(scores) / REFERENCE_STD)

where:
  std(scores): population standard deviation of the DIUCP values
  REFERENCE_STD: the standard deviation at which consistency reaches 0.00
                 Default: 0.25 (empirically: very inconsistent behavior)

Examples:
  scores=[0.80, 0.82, 0.79] → std≈0.013 → consistency≈0.95 (very consistent)
  scores=[0.80, 0.20, 0.60] → std≈0.245 → consistency≈0.02 (very inconsistent)
  scores=[0.50, 0.50, 0.50] → std=0.00  → consistency=1.00 (perfectly consistent)

Single-session participants: None (not enough data for std computation).
Two or more sessions: consistency is computable.

WINDOW
======
Only the most recent N_SESSIONS_WINDOW scored sessions are used. Older sessions
decay out of the window as new ones arrive. This prevents very old behavior from
dominating the consistency estimate for long-tenured participants.

INVARIANTS
==========
- All arithmetic uses Decimal. No floats anywhere — Decimal.sqrt() is used
  with localcontext(prec=28) for the population standard deviation.
- Result is quantized to 4 decimal places.
- Result is always in [0.0000, 1.0000].
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, localcontext

# ---------------------------------------------------------------------------
# Tunable parameters (can be overridden via DiucpConfigV1 in future if needed)
# ---------------------------------------------------------------------------

# Standard deviation at which consistency reaches 0.00.
# A DIUCP range of ~0.80 (0.00–0.80 typical range) with REFERENCE_STD=0.25
# means the consistency score hits 0 well before maximum variance.
REFERENCE_STD: Decimal = Decimal("0.25")

# How many prior sessions to use. More → smoother; fewer → more responsive.
N_SESSIONS_WINDOW: int = 10


# ---------------------------------------------------------------------------
# Pure computation (no DB)
# ---------------------------------------------------------------------------

def compute_behavioral_consistency(
    scores: list[Decimal],
    reference_std: Decimal = REFERENCE_STD,
) -> Decimal | None:
    """
    Compute behavioral_consistency from a list of prior DIUCP scores.

    Returns None if fewer than 2 scores are provided (consistency undefined
    with a single data point — there is no variation to measure).

    Args:
        scores: List of Decimal DIUCP values from prior scored sessions.
                Should already be limited to the window (caller's responsibility).
        reference_std: Standard deviation at which consistency reaches 0.00.
                       Defaults to REFERENCE_STD (module constant). Pass
                       DiucpConfigV1.consistency_reference_std to make the
                       computation fully config-driven and covered by config_hash.

    Returns:
        Decimal in [0.0000, 1.0000], or None.
    """
    if len(scores) < 2:
        return None

    # The ENTIRE computation runs under an explicit prec=28 context, not just
    # sqrt(): mean, variance and the final division are all context-sensitive.
    # Without this, a caller (or library) that mutates the global Decimal
    # context would silently change the result — a determinism violation.
    with localcontext() as ctx:
        ctx.prec = 28

        n = Decimal(len(scores))
        mean = sum(scores) / n

        # Population variance (not sample variance — we use all available sessions)
        variance = sum((s - mean) ** 2 for s in scores) / n

        # Decimal.sqrt() — no float conversion anywhere.
        std = variance.sqrt()

        # Clamp to [0, 1] before quantizing
        raw = Decimal("1") - min(Decimal("1"), std / reference_std)
        return raw.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
