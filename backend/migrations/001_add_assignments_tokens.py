"""
Migration 001 — Add assignments, simulation_tokens, and token_id to simulation_sessions.

This migration implements the privacy-preserving evaluation architecture:
- assignments: evaluation batches with case lists (PII in recipient_emails is nulled post-send)
- simulation_tokens: opaque tokens with NO identity information
- simulation_sessions.token_id: links sessions to anonymous tokens
- CHECK constraint: token_id and user_id are mutually exclusive (privacy invariant)

The CHECK constraint has a third branch (NULL, NULL) for legacy sessions
created before this migration. TODO: eliminate after legacy migration.

Run: python -m migrations.001_add_assignments_tokens
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text
from app.db import engine


STATEMENTS = [
    # 1. Assignment status enum
    "CREATE TYPE assignmentstatus AS ENUM ('ACTIVE', 'CLOSED')",

    # 2. Assignments table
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

    # 3. Simulation tokens table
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

    # 4. Add token_id to simulation_sessions
    "ALTER TABLE simulation_sessions ADD COLUMN token_id UUID REFERENCES simulation_tokens(token)",

    # 5. CHECK constraint: token_id XOR user_id (privacy invariant)
    """ALTER TABLE simulation_sessions ADD CONSTRAINT ck_simulation_sessions_token_xor_user CHECK (
        (token_id IS NOT NULL AND user_id IS NULL) OR
        (token_id IS NULL AND user_id IS NOT NULL) OR
        (token_id IS NULL AND user_id IS NULL)
    )""",

    # 6. Partial index for fast token_id lookups
    """CREATE INDEX ix_simulation_sessions_token_id
       ON simulation_sessions (token_id) WHERE token_id IS NOT NULL""",
]

DOWNGRADE_STATEMENTS = [
    "ALTER TABLE simulation_sessions DROP CONSTRAINT IF EXISTS ck_simulation_sessions_token_xor_user",
    "DROP INDEX IF EXISTS ix_simulation_sessions_token_id",
    "ALTER TABLE simulation_sessions DROP COLUMN IF EXISTS token_id",
    "DROP TABLE IF EXISTS simulation_tokens",
    "DROP TABLE IF EXISTS assignments",
    "DROP TYPE IF EXISTS assignmentstatus",
]


async def upgrade():
    async with engine.begin() as conn:
        for stmt in STATEMENTS:
            await conn.execute(text(stmt))
    print("Migration 001 — upgrade complete.")


async def downgrade():
    async with engine.begin() as conn:
        for stmt in DOWNGRADE_STATEMENTS:
            await conn.execute(text(stmt))
    print("Migration 001 — downgrade complete.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--down", action="store_true", help="Run downgrade")
    args = parser.parse_args()

    if args.down:
        asyncio.run(downgrade())
    else:
        asyncio.run(upgrade())
