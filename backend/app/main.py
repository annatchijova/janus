"""
Janus API — FastAPI entry point.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .core.diucp_config import DEFAULT_CONFIG
from .core.schema_version import DIUCP_SPEC_VERSION
from .db import engine, get_db
from .models import Base  # imports all models so SQLAlchemy resolves relationships
from .rate_limit import limiter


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

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Security headers — applied to every response
# ---------------------------------------------------------------------------

_SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-XSS-Protection": "0",  # disable legacy XSS filter; CSP is the correct control
}
# HSTS is only meaningful over HTTPS — skip in development
if settings.env != "development":
    _SECURITY_HEADERS["Strict-Transport-Security"] = (
        "max-age=63072000; includeSubDomains; preload"
    )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    for header, value in _SECURITY_HEADERS.items():
        response.headers[header] = value
    return response

from .api.v1 import bundle, cases, config, sessions, reports, replay, companies, users
from .api.v1 import sim_auth, sim_sessions, surface
from .api.v1 import assignments_api, sim_report, insights, org_report, webhooks, stripe_webhook, me, me_sessions, audit_api, trends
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
app.include_router(sim_report.router, prefix="/api/v1")
app.include_router(sim_sessions.router, prefix="/api/v1")
app.include_router(surface.router, prefix="/api/v1")
app.include_router(assignments_api.router, prefix="/api/v1")
app.include_router(insights.router, prefix="/api/v1")
app.include_router(org_report.router, prefix="/api/v1")
app.include_router(audit_api.router, prefix="/api/v1")
app.include_router(trends.router, prefix="/api/v1")
app.include_router(webhooks.router, prefix="/api/v1")
app.include_router(stripe_webhook.router, prefix="/api/v1")
app.include_router(me.router, prefix="/api/v1")
# Historial personal autenticado (P1): sesiones identificadas vía JWT de Clerk
app.include_router(me_sessions.router, prefix="/api/v1")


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
    from .llm.dispatcher import get_llm_stats

    return {
        "status": "ok",
        "engine_version": DIUCP_SPEC_VERSION,
        "config_hash": DEFAULT_CONFIG.config_hash,
        "llm": {
            "backend": settings.llm_backend,
            **get_llm_stats(),
        },
    }


# ---------------------------------------------------------------------------
# Status — readiness probe (checks DB connectivity)
# Used by Cloud Run startup/readiness check and operator dashboards.
# Returns 503 if DB is unreachable.
# ---------------------------------------------------------------------------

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
