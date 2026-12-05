"""Add email_open and hover_body to the eventtype enum

The interface has always emitted these two signals, but neither existed in
the enum, so every one of them was dropped before scoring. They are stored
for timing analysis and contribute to no scoring axis.

Revision ID: f2a7c91b4e38
Revises: e1f3a5c7b9d2
Create Date: 2026-12-05

"""
from alembic import op

revision = "f2a7c91b4e38"
down_revision = "e1f3a5c7b9d2"
branch_labels = None
depends_on = None

NEW_VALUES = ("email_open", "hover_body")


def upgrade() -> None:
    # PostgreSQL 12+ allows ADD VALUE inside a transaction as long as the new
    # value is not used in the same transaction; this migration only adds.
    for value in NEW_VALUES:
        op.execute(f"ALTER TYPE eventtype ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    # Intentionally not reversed. PostgreSQL cannot drop a value from an enum
    # type; it requires rebuilding the type and rewriting every dependent
    # column, which would fail outright for any row already using the value.
    # Removing an in-use value is a data migration, not a schema rollback.
    pass
