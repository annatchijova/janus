"""add_config_hash_to_simulation_sessions

Revision ID: b3f91c5a8d22
Revises: a86e6d3e73b7
Create Date: 2026-06-23

Adds config_hash column to simulation_sessions.

config_hash is the SHA-256 of DiucpConfigV1's canonical parameter blob
(weights + risk thresholds + noise model + config_version). It provides
a separate audit dimension from trace_hash:
  - trace_hash  → "same events + same engine = same score"
  - config_hash → "same scoring parameters were in effect"

A mismatch between stored config_hash and the current engine's config_hash
during replay signals that parameters changed between sessions.

Nullable: pre-migration rows have no config_hash. This is a known limitation
documented in ReplayResponse.config_verification.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "b3f91c5a8d22"
down_revision = "a86e6d3e73b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "simulation_sessions",
        sa.Column("config_hash", sa.String(length=64), nullable=True),
    )
    # Index for potential future queries filtering by config_hash
    # (e.g. "find all sessions scored with config X")
    op.create_index(
        "ix_simulation_sessions_config_hash",
        "simulation_sessions",
        ["config_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_simulation_sessions_config_hash",
        table_name="simulation_sessions",
    )
    op.drop_column("simulation_sessions", "config_hash")
