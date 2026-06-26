"""add_session_unique_constraints

Revision ID: c5e2b9f31f42
Revises: c4d1a8f20e31
Create Date: 2026-06-26

Idempotency race-condition guards (formerly standalone
backend/migrations/002). Folded into the alembic chain.

Implemented as table-level UNIQUE constraints to match the ORM model
(simulation_sessions.__table_args__: uq_session_token_case,
uq_session_idempotency_key). In PostgreSQL a plain UNIQUE constraint is
equivalent to a partial unique index WHERE col IS NOT NULL, because NULLs
are never equal under a UNIQUE constraint — so legacy/admin sessions
(token_id NULL) and header-less requests (idempotency_key NULL) are still
exempt from the uniqueness check, exactly as intended.

Using constraints (not partial indexes) keeps `alembic check` green: the
migration-built schema matches Base.metadata with no drift.
"""
from __future__ import annotations

from alembic import op

revision = "c5e2b9f31f42"
down_revision = "c4d1a8f20e31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_session_token_case", "simulation_sessions", ["token_id", "case_id"]
    )
    op.create_unique_constraint(
        "uq_session_idempotency_key", "simulation_sessions", ["idempotency_key"]
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_session_idempotency_key", "simulation_sessions", type_="unique"
    )
    op.drop_constraint(
        "uq_session_token_case", "simulation_sessions", type_="unique"
    )
