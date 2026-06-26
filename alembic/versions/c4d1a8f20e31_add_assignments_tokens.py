"""add_assignments_tokens

Revision ID: c4d1a8f20e31
Revises: b3f91c5a8d22
Create Date: 2026-06-26

Privacy-preserving evaluation architecture (formerly standalone
backend/migrations/001). Folded into the alembic chain so a single
`alembic upgrade head` builds the full schema the ORM requires.

Adds:
- assignments: evaluation batches with case lists (PII in recipient_emails
  is nulled post-send).
- simulation_tokens: opaque tokens with NO identity information.
- simulation_sessions.token_id: links sessions to anonymous tokens.
- CHECK ck_simulation_sessions_token_xor_user: token_id and user_id are
  mutually exclusive (privacy invariant). The third (NULL, NULL) branch
  covers legacy/admin sessions.

The standalone migration also created a partial index on token_id; it is
omitted here because the composite UNIQUE constraint uq_session_token_case
(token_id, case_id), added in the next revision, already indexes token_id
as its leftmost column — a separate token_id index would be redundant.
"""
from __future__ import annotations

from alembic import op

revision = "c4d1a8f20e31"
down_revision = "b3f91c5a8d22"
branch_labels = None
depends_on = None


_UPGRADE = [
    "CREATE TYPE assignmentstatus AS ENUM ('ACTIVE', 'CLOSED')",
    """CREATE TABLE assignments (
        id              UUID PRIMARY KEY,
        name            TEXT NOT NULL,
        case_ids        VARCHAR(64)[] NOT NULL,
        recipient_emails VARCHAR(256)[],
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        expires_at      TIMESTAMPTZ NOT NULL,
        status          assignmentstatus NOT NULL DEFAULT 'ACTIVE',
        max_tokens      INTEGER NOT NULL
    )""",
    """CREATE TABLE simulation_tokens (
        token           UUID PRIMARY KEY,
        assignment_id   UUID NOT NULL REFERENCES assignments(id),
        sent_at         TIMESTAMPTZ,
        failed_at       TIMESTAMPTZ,
        redeemed_at     TIMESTAMPTZ,
        first_used_at   TIMESTAMPTZ,
        completed_at    TIMESTAMPTZ,
        expires_at      TIMESTAMPTZ NOT NULL
    )""",
    "ALTER TABLE simulation_sessions ADD COLUMN token_id UUID REFERENCES simulation_tokens(token)",
    """ALTER TABLE simulation_sessions ADD CONSTRAINT ck_simulation_sessions_token_xor_user CHECK (
        (token_id IS NOT NULL AND user_id IS NULL) OR
        (token_id IS NULL AND user_id IS NOT NULL) OR
        (token_id IS NULL AND user_id IS NULL)
    )""",
]

_DOWNGRADE = [
    "ALTER TABLE simulation_sessions DROP CONSTRAINT IF EXISTS ck_simulation_sessions_token_xor_user",
    "ALTER TABLE simulation_sessions DROP COLUMN IF EXISTS token_id",
    "DROP TABLE IF EXISTS simulation_tokens",
    "DROP TABLE IF EXISTS assignments",
    "DROP TYPE IF EXISTS assignmentstatus",
]


def upgrade() -> None:
    for stmt in _UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in _DOWNGRADE:
        op.execute(stmt)
