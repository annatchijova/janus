"""add_released_cohort_reports

Revision ID: e1f3a5c7b9d2
Revises: a1b2c3d4e5f6
Create Date: 2026-07-24

Tabla para el guard de intersección de cohortes (core/cohort_privacy.py):
una fila por assignment con el conjunto de session_ids de la última
cohorte efectivamente liberada a HR. Antes de liberar una cohorte nueva
para una empresa se compara contra las filas de OTROS assignments de la
misma empresa; si la diferencia simétrica es chica pero no vacía, se
bloquea el release (ver ReleasedCohortReport docstring).
"""
from __future__ import annotations

from alembic import op

revision = "e1f3a5c7b9d2"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


_UPGRADE = [
    """CREATE TABLE released_cohort_reports (
        id              UUID PRIMARY KEY,
        company_id      UUID NOT NULL REFERENCES companies(id),
        assignment_id   UUID NOT NULL REFERENCES assignments(id),
        session_ids     VARCHAR(36)[] NOT NULL,
        released_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_released_cohort_reports_assignment_id UNIQUE (assignment_id)
    )""",
    "CREATE INDEX ix_released_cohort_reports_company_id ON released_cohort_reports (company_id)",
]

_DOWNGRADE = [
    "DROP TABLE IF EXISTS released_cohort_reports",
]


def upgrade() -> None:
    for stmt in _UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in _DOWNGRADE:
        op.execute(stmt)
