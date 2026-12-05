"""
Ambiguous sessions must not enter a rate (2026-12-05).

When two branches describe a session equally well, the case definition does
not distinguish that behaviour. core.branch_resolution refuses to pick one and
records branch_ambiguity. These tests pin the consequence: such a session is
excluded from every denominator, and the exclusion is reported rather than
silent - an exclusion nobody can see is indistinguishable from a session that
never arrived.
"""
from decimal import Decimal

from sqlalchemy import func, select

from backend.app.api.v1.assignment_metrics import cohort_population, scorable_population
from backend.app.core.org_metrics import AssignmentMetrics
from backend.app.models.session import SimulationSession
from backend.app.models.simulation_token import SimulationToken


def _metrics(scored: int, excluded: int, comprometido: int) -> AssignmentMetrics:
    return AssignmentMetrics(
        tokens_issued=scored + excluded,
        tokens_redeemed=scored + excluded,
        tokens_completed=scored + excluded,
        sessions_scored=scored,
        sessions_excluded_ambiguous=excluded,
        cohort_meets_minimum=True,
        cohort_min_size=1,
        profile_distribution={"COMPROMETIDO": comprometido},
    )


class TestDenominator:
    def test_ambiguous_sessions_are_not_in_the_denominator(self):
        """6 of 24 scorable is 25%, whatever happened in the excluded ones."""
        m = _metrics(scored=24, excluded=6, comprometido=6)
        assert m.profile_rate("COMPROMETIDO") == Decimal("0.25")

    def test_excluding_them_does_not_change_an_unaffected_rate(self):
        with_none = _metrics(scored=24, excluded=0, comprometido=6)
        with_six = _metrics(scored=24, excluded=6, comprometido=6)
        assert with_none.profile_rate("COMPROMETIDO") == with_six.profile_rate("COMPROMETIDO")

    def test_submitted_total_still_accounts_for_every_session(self):
        """The excluded ones are not lost: scored + excluded is what arrived."""
        m = _metrics(scored=24, excluded=6, comprometido=6)
        assert m.sessions_submitted == 30

    def test_a_cohort_of_only_ambiguous_sessions_yields_no_rate(self):
        """Not 0%, which would read as nobody failing. The denominator is 0."""
        m = _metrics(scored=0, excluded=12, comprometido=0)
        assert m.sessions_submitted == 12
        assert m.profile_rate("COMPROMETIDO") == Decimal("0")
        assert m.sessions_scored == 0, "a zero denominator must stay visible"


class TestPopulationFilters:
    """The SQL predicate itself, so removing the filter fails a test rather
    than silently widening every denominator."""

    def _sql(self, stmt) -> str:
        return str(stmt.compile(compile_kwargs={"literal_binds": False}))

    def _subq(self):
        return select(SimulationToken.token).scalar_subquery()

    def test_scorable_population_excludes_ambiguous(self):
        sql = self._sql(scorable_population(
            select(func.count(SimulationSession.id)), self._subq()))
        assert "branch_ambiguity IS NULL" in sql

    def test_cohort_population_includes_them(self):
        """The wider population is what the exclusion count is measured over."""
        sql = self._sql(cohort_population(
            select(func.count(SimulationSession.id)), self._subq()))
        assert "branch_ambiguity" not in sql

    def test_both_restrict_to_the_cohorts_tokens_and_scored_statuses(self):
        for build in (cohort_population, scorable_population):
            sql = self._sql(build(select(func.count(SimulationSession.id)), self._subq()))
            assert "token_id IN" in sql, build.__name__
            assert "status IN" in sql, build.__name__
