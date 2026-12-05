"""Add branch_ambiguity to simulation_sessions

Records why a session's branch could not be named. NULL means it resolved
cleanly. Distinct from decision_path=NONE, which is a real observed outcome.

Revision ID: a3d8f15c7b92
Revises: f2a7c91b4e38
Create Date: 2026-12-05

"""
import sqlalchemy as sa
from alembic import op

revision = "a3d8f15c7b92"
down_revision = "f2a7c91b4e38"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "simulation_sessions",
        sa.Column("branch_ambiguity", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("simulation_sessions", "branch_ambiguity")
