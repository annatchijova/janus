"""add stripe_customer_id to companies

Revision ID: f1a3b5c9d02e
Revises: e8f2a1c04b93
Create Date: 2026-06-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "f1a3b5c9d02e"
down_revision = "e8f2a1c04b93"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column("stripe_customer_id", sa.String(128), nullable=True),
    )
    op.create_unique_constraint(
        "uq_companies_stripe_customer_id",
        "companies",
        ["stripe_customer_id"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_companies_stripe_customer_id", "companies", type_="unique")
    op.drop_column("companies", "stripe_customer_id")
