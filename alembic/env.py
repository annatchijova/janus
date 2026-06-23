"""
Alembic env.py — Janus async SQLAlchemy setup.

Uses asyncpg driver via run_sync() bridge so Alembic (sync) can drive
migrations against an async engine without spawning a separate event loop.

URL override priority:
  1. JANUS_DATABASE_URL environment variable
  2. sqlalchemy.url from alembic.ini

All models must be imported before autogenerate runs so their metadata
is registered. The import of backend.app.models triggers all declarative
model registrations.
"""
import asyncio
import os
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# ---------------------------------------------------------------------------
# Import all models so SQLAlchemy metadata is populated
# ---------------------------------------------------------------------------
from backend.app.models.base import Base
import backend.app.models  # noqa: F401 — registers all models

# ---------------------------------------------------------------------------
# Alembic Config
# ---------------------------------------------------------------------------
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Override sqlalchemy.url from env var if present
_db_url = os.getenv("JANUS_DATABASE_URL")
if _db_url:
    # Alembic requires psycopg2-style URL for sync driver; we keep asyncpg for
    # the actual connection but set it here so offline mode can generate SQL.
    config.set_main_option("sqlalchemy.url", _db_url)

target_metadata = Base.metadata


# ---------------------------------------------------------------------------
# Offline mode — generate SQL without connecting
# ---------------------------------------------------------------------------

def run_migrations_offline() -> None:
    """Emit DDL SQL to stdout without a live DB connection."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        # Render the naming_convention-aware constraint names
        render_as_batch=False,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


# ---------------------------------------------------------------------------
# Online mode — async engine → sync bridge
# ---------------------------------------------------------------------------

def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        # Use naming_convention from Base.metadata
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and drive migrations via run_sync()."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
