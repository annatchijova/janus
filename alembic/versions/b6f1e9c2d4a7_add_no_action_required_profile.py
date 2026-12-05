"""Add the no-action-required behavioral profile.

The profile records an outcome where the scenario requires no operational
change. Verification remains a separate scoring axis.

Revision ID: b6f1e9c2d4a7
Revises: a3d8f15c7b92
Create Date: 2026-12-05
"""

from alembic import op

revision = "b6f1e9c2d4a7"
down_revision = "a3d8f15c7b92"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE behavioralprofile ADD VALUE IF NOT EXISTS 'NO_ACTION_REQUIRED'")


def downgrade() -> None:
    # PostgreSQL cannot remove an enum value while stored sessions may use it.
    pass
