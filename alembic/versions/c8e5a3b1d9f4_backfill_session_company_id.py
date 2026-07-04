"""backfill company_id on simulation_sessions

Revision ID: c8e5a3b1d9f4
Revises: b7d4f2a9c1e8
Create Date: 2026-07-02

Bug de aislamiento multi-tenant: los dos flujos de creación de SimulationSession
nunca seteaban company_id, pero seis endpoints de admin (GET /sessions, reports,
replay, bundle, companies, users) filtran por `SimulationSession.company_id ==
company.id`. Con company_id siempre NULL, esos endpoints devolvían vacío
(fail-closed) — control ilusorio y funcionalmente roto.

El código de creación ya se corrigió (sim_sessions.py, sessions.py). Esta
migración backfillea las filas EXISTENTES desde la relación real de tenant:
  - flujo token:  session.token_id → simulation_tokens.assignment_id → assignments.company_id
  - flujo user:   session.user_id  → users.company_id
Las sesiones anónimas (sin token ni user) quedan con company_id NULL — correcto.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "c8e5a3b1d9f4"
down_revision = "b7d4f2a9c1e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    # Flujo token: company_id vía token → assignment.
    bind.execute(sa.text(
        """
        UPDATE simulation_sessions AS s
        SET company_id = a.company_id
        FROM simulation_tokens AS t
        JOIN assignments AS a ON a.id = t.assignment_id
        WHERE s.token_id = t.token
          AND s.company_id IS NULL
        """
    ))

    # Flujo user: company_id vía user.
    bind.execute(sa.text(
        """
        UPDATE simulation_sessions AS s
        SET company_id = u.company_id
        FROM users AS u
        WHERE s.user_id = u.id
          AND s.company_id IS NULL
        """
    ))


def downgrade() -> None:
    # No-op: no se puede distinguir de forma segura los company_id backfilled de
    # los escritos por el runtime. La columna se mantiene.
    pass
