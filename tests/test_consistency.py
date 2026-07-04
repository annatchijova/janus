"""
Tests for compute_behavioral_consistency() — Fase 4-A.3.

Verified:
- None for < 2 scores
- 1.0000 for zero-variance sequence
- value decreases as spread increases
- result always in [0.0000, 1.0000]
- result is a Decimal (no float)
- result has 4 decimal places
- high std → approaches 0
- order independence (same scores, different order → same result)
- single session → None
- two sessions → computable
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from backend.app.core.consistency import (
    REFERENCE_STD,
    compute_behavioral_consistency,
)


class TestComputeBehavioralConsistency:
    def test_none_for_empty_list(self):
        assert compute_behavioral_consistency([]) is None

    def test_none_for_single_score(self):
        assert compute_behavioral_consistency([Decimal("0.80")]) is None

    def test_computable_for_two_scores(self):
        result = compute_behavioral_consistency([Decimal("0.80"), Decimal("0.82")])
        assert result is not None

    def test_returns_decimal(self):
        result = compute_behavioral_consistency([Decimal("0.80"), Decimal("0.82")])
        assert isinstance(result, Decimal)

    def test_four_decimal_places(self):
        result = compute_behavioral_consistency([Decimal("0.80"), Decimal("0.82")])
        assert result is not None
        # Quantized to 4 places: sign of the exponent is -4
        assert result == result.quantize(Decimal("0.0001"))

    def test_perfect_consistency_zero_variance(self):
        """Identical scores → std=0 → consistency=1.0000."""
        scores = [Decimal("0.75"), Decimal("0.75"), Decimal("0.75")]
        assert compute_behavioral_consistency(scores) == Decimal("1.0000")

    def test_consistency_in_unit_interval(self):
        """Result is always between 0 and 1."""
        test_cases = [
            [Decimal("0.10"), Decimal("0.90")],           # max spread
            [Decimal("0.50"), Decimal("0.50"), Decimal("0.50")],  # zero variance
            [Decimal("0.80"), Decimal("0.82"), Decimal("0.79")],  # tight cluster
            [Decimal("0.20"), Decimal("0.80"), Decimal("0.40"), Decimal("0.60")],
        ]
        for scores in test_cases:
            result = compute_behavioral_consistency(scores)
            assert result is not None
            assert Decimal("0") <= result <= Decimal("1"), (
                f"Result {result} out of [0, 1] for scores {scores}"
            )

    def test_lower_consistency_for_wider_spread(self):
        """Wider spread → lower consistency."""
        tight = [Decimal("0.80"), Decimal("0.82"), Decimal("0.81")]
        wide = [Decimal("0.20"), Decimal("0.80"), Decimal("0.50")]
        c_tight = compute_behavioral_consistency(tight)
        c_wide = compute_behavioral_consistency(wide)
        assert c_tight is not None and c_wide is not None
        assert c_tight > c_wide

    def test_extreme_spread_approaches_zero(self):
        """Spread ≥ REFERENCE_STD → consistency ≤ 0.0000, clamped at 0."""
        # Alternating 0.0 and 1.0 — maximum possible spread
        scores = [Decimal("0.00"), Decimal("1.00")] * 5
        result = compute_behavioral_consistency(scores)
        assert result is not None
        assert result == Decimal("0.0000")

    def test_order_independence(self):
        """Same scores in different order → same consistency."""
        s1 = [Decimal("0.30"), Decimal("0.70"), Decimal("0.50")]
        s2 = [Decimal("0.70"), Decimal("0.50"), Decimal("0.30")]
        assert compute_behavioral_consistency(s1) == compute_behavioral_consistency(s2)

    def test_reference_std_at_boundary(self):
        """Population std == REFERENCE_STD → consistency == 0.0000."""
        # Build two scores whose pop std equals REFERENCE_STD.
        # For two values a, b: pop_std = |b - a| / 2
        # So |b - a| / 2 = REFERENCE_STD → |b - a| = 2 * REFERENCE_STD
        half = REFERENCE_STD
        mid = Decimal("0.50")
        scores = [mid - half, mid + half]
        result = compute_behavioral_consistency(scores)
        assert result is not None
        assert result == Decimal("0.0000")

    def test_many_sessions_same_value(self):
        """10 sessions all the same → consistency=1.0000."""
        scores = [Decimal("0.65")] * 10
        assert compute_behavioral_consistency(scores) == Decimal("1.0000")

    def test_consistency_increases_toward_stability(self):
        """Adding a score near the mean increases (or maintains) consistency."""
        scores_3 = [Decimal("0.80"), Decimal("0.82"), Decimal("0.78")]
        # Add a score exactly at the mean
        mean_3 = sum(scores_3) / Decimal(3)
        scores_4 = scores_3 + [mean_3]
        c3 = compute_behavioral_consistency(scores_3)
        c4 = compute_behavioral_consistency(scores_4)
        assert c3 is not None and c4 is not None
        # Adding a score at the mean reduces std → consistency can't decrease
        assert c4 >= c3

    def test_immune_to_global_decimal_context_mutation(self):
        """
        Regresión de determinismo: el resultado NO puede depender del contexto
        Decimal global. Bug histórico: solo sqrt() corría bajo prec=28; mean,
        varianza y la división final usaban el contexto ambiente — un caller
        (o librería) que mutara getcontext().prec cambiaba silenciosamente la
        consistency para los mismos scores.
        """
        from decimal import getcontext, setcontext, Context

        # Scores con división no exacta (mean = sum/7 no termina) para que la
        # precisión ambiente afecte el resultado si se filtra.
        scores = [
            Decimal("0.71"), Decimal("0.13"), Decimal("0.59"), Decimal("0.97"),
            Decimal("0.31"), Decimal("0.83"), Decimal("0.47"),
        ]
        baseline = compute_behavioral_consistency(scores)

        saved = getcontext()
        try:
            setcontext(Context(prec=6))
            degraded_ctx_result = compute_behavioral_consistency(scores)
        finally:
            setcontext(saved)

        assert degraded_ctx_result == baseline
