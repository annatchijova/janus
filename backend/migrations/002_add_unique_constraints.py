"""
Migration 002 — Add UNIQUE constraints for idempotency race conditions.

Fixes two P0 race conditions:
- token_id + case_id: concurrent tabs submitting same case for same token
- idempotency_key: concurrent requests with same Idempotency-Key header

Both constraints use partial indexes (WHERE ... IS NOT NULL) because:
- token_id is NULL for legacy/admin sessions
- idempotency_key is NULL when the header is not provided

Run: python -m migrations.002_add_unique_constraints
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text
from app.db import engine


STATEMENTS = [
    # 1. UNIQUE(token_id, case_id) — one session per token+case
    #    Partial: only when token_id is not NULL (legacy sessions have NULL token_id)
    """CREATE UNIQUE INDEX IF NOT EXISTS uq_session_token_case
       ON simulation_sessions (token_id, case_id)
       WHERE token_id IS NOT NULL""",

    # 2. UNIQUE(idempotency_key) — one session per idempotency key
    #    Partial: only when idempotency_key is not NULL
    """CREATE UNIQUE INDEX IF NOT EXISTS uq_session_idempotency_key
       ON simulation_sessions (idempotency_key)
       WHERE idempotency_key IS NOT NULL""",
]

DOWNGRADE_STATEMENTS = [
    "DROP INDEX IF EXISTS uq_session_idempotency_key",
    "DROP INDEX IF EXISTS uq_session_token_case",
]


async def upgrade():
    async with engine.begin() as conn:
        for stmt in STATEMENTS:
            await conn.execute(text(stmt))
    print("Migration 002 — upgrade complete.")


async def downgrade():
    async with engine.begin() as conn:
        for stmt in DOWNGRADE_STATEMENTS:
            await conn.execute(text(stmt))
    print("Migration 002 — downgrade complete.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--down", action="store_true", help="Run downgrade")
    args = parser.parse_args()

    if args.down:
        asyncio.run(downgrade())
    else:
        asyncio.run(upgrade())
