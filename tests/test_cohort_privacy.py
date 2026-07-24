"""
Tests unitarios de check_cohort_overlap (core/cohort_privacy.py) — la
guardia de intersección entre cohortes que complementa a cohort_min_size.

Contrato verificado:
- diferencia simétrica no vacía y menor que cohort_min_size → bloquea
- diferencia vacía (misma cohorte exacta) → no bloquea, nada nuevo que restar
- diferencia >= cohort_min_size → no bloquea, el grupo diferencial ya es
  una cohorte suficientemente grande por sí solo
- compara contra CADA liberación previa, no solo la primera
- ignora releases de otras empresas (eso lo filtra el caller en la query;
  acá se prueba que la función usa exactamente la lista que se le pasa)
"""
from __future__ import annotations

from backend.app.core.cohort_privacy import check_cohort_overlap

COHORT_MIN = 5


def _ids(n: int, prefix: str = "s") -> set[str]:
    return {f"{prefix}{i}" for i in range(n)}


class TestBlocksSmallDifference:
    def test_diff_of_one_blocks(self):
        full_team = _ids(6)
        minus_one = set(list(full_team)[:-1])  # 5 de los 6

        result = check_cohort_overlap(
            new_session_ids=minus_one,
            previous_releases=[("other-assignment", full_team)],
            cohort_min_size=COHORT_MIN,
        )
        assert result.blocked is True
        assert result.conflicting_assignment_id == "other-assignment"
        assert result.overlap_diff_size == 1

    def test_diff_just_below_threshold_blocks(self):
        base = _ids(10)
        new = set(list(base)[:-4])  # difiere en 4 (< cohort_min_size=5)

        result = check_cohort_overlap(
            new_session_ids=new,
            previous_releases=[("other-assignment", base)],
            cohort_min_size=COHORT_MIN,
        )
        assert result.blocked is True
        assert result.overlap_diff_size == 4


class TestDoesNotBlockSafeCases:
    def test_identical_cohort_does_not_block(self):
        same = _ids(6)
        result = check_cohort_overlap(
            new_session_ids=same,
            previous_releases=[("other-assignment", set(same))],
            cohort_min_size=COHORT_MIN,
        )
        assert result.blocked is False

    def test_diff_at_threshold_does_not_block(self):
        base = _ids(10)
        new = set(list(base)[:-5])  # difiere exactamente en cohort_min_size

        result = check_cohort_overlap(
            new_session_ids=new,
            previous_releases=[("other-assignment", base)],
            cohort_min_size=COHORT_MIN,
        )
        assert result.blocked is False

    def test_completely_disjoint_large_cohorts_do_not_block(self):
        result = check_cohort_overlap(
            new_session_ids=_ids(6, prefix="a"),
            previous_releases=[("other-assignment", _ids(6, prefix="b"))],
            cohort_min_size=COHORT_MIN,
        )
        assert result.blocked is False

    def test_no_previous_releases_does_not_block(self):
        result = check_cohort_overlap(
            new_session_ids=_ids(6),
            previous_releases=[],
            cohort_min_size=COHORT_MIN,
        )
        assert result.blocked is False


class TestChecksEveryPriorRelease:
    def test_conflict_found_even_if_not_first_in_list(self):
        safe_prior = _ids(6, prefix="x")
        conflicting_prior = _ids(6, prefix="s")
        new = set(list(conflicting_prior)[:-1])  # 5 de los 6 de "s"

        result = check_cohort_overlap(
            new_session_ids=new,
            previous_releases=[
                ("safe-assignment", safe_prior),
                ("conflicting-assignment", conflicting_prior),
            ],
            cohort_min_size=COHORT_MIN,
        )
        assert result.blocked is True
        assert result.conflicting_assignment_id == "conflicting-assignment"
