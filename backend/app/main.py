"""
Janus API — FastAPI entry point.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .core.diucp_config import DEFAULT_CONFIG
from .core.schema_version import DIUCP_SPEC_VERSION
from .db import engine, get_db
from .models import Base  # imports all models so SQLAlchemy resolves relationships


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: verify DB connection (migrations run via Alembic, not here)
    async with engine.begin() as conn:
        await conn.execute(text("SELECT 1"))
    yield
    # Shutdown
    await engine.dispose()


app = FastAPI(
    title="Janus",
    description="Social Engineering Simulator — deterministic semiotic engine",
    version=DIUCP_SPEC_VERSION,
    docs_url="/docs" if settings.env == "development" else None,
    redoc_url=None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"] if settings.env == "development" else [],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from .api.v1 import bundle, cases, config, sessions, reports, replay, companies, users
from .api.v1 import sim_auth, sim_sessions, surface
app.include_router(cases.router, prefix="/api/v1")
app.include_router(sessions.router, prefix="/api/v1")
app.include_router(reports.router, prefix="/api/v1")
app.include_router(replay.router, prefix="/api/v1")
app.include_router(bundle.router, prefix="/api/v1")
app.include_router(config.router, prefix="/api/v1")
app.include_router(companies.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")
# Simulation flow — privacy-preserving (cookie auth, no identity)
app.include_router(sim_auth.router, prefix="/api/v1")
app.include_router(sim_sessions.router, prefix="/api/v1")
app.include_router(surface.router, prefix="/api/v1")


# ---------------------------------------------------------------------------
# Health — liveness probe (no DB check, always fast)
# Used by Cloud Run liveness check: must respond < 1s.
# ---------------------------------------------------------------------------

@app.get("/health", tags=["ops"])
async def health() -> dict:
    """
    Liveness probe. Returns 200 as long as the process is alive.
    Does NOT check DB — use /api/v1/status for readiness.
    """
    return {
        "status": "ok",
        "engine_version": DIUCP_SPEC_VERSION,
        "config_hash": DEFAULT_CONFIG.config_hash,
    }


# ---------------------------------------------------------------------------
# Status — readiness probe (checks DB connectivity)
# Used by Cloud Run startup/readiness check and operator dashboards.
# Returns 503 if DB is unreachable.
# ---------------------------------------------------------------------------

from fastapi.responses import JSONResponse

@app.get("/api/v1/status", tags=["ops"])
async def status(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    """
    Readiness probe. Checks DB connectivity.

    200: all systems operational
    503: DB unreachable — service should not receive traffic

    Includes engine version and config fingerprint for operator verification.
    Not a substitute for GET /api/v1/config (which includes full parameter detail).
    """
    db_ok = False
    db_error: str | None = None
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        db_error = type(exc).__name__

    payload = {
        "engine_version": DIUCP_SPEC_VERSION,
        "config_hash": DEFAULT_CONFIG.config_hash,
        "db": "ok" if db_ok else "error",
    }
    if db_error:
        payload["db_error"] = db_error

    status_code = 200 if db_ok else 503
    return JSONResponse(content=payload, status_code=status_code)
