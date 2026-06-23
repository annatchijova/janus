"""
Janus API — FastAPI entry point.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .config import settings
from .db import engine
from .models.base import Base


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: verify DB connection (migrations run via Alembic, not here)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: c.execute(c.text("SELECT 1")))
    yield
    # Shutdown
    await engine.dispose()


app = FastAPI(
    title="Janus",
    description="Social Engineering Simulator — deterministic semiotic engine",
    version="0.1.0",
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

# Routers (added as they are built)
# from .api.v1 import sessions, reports, companies
# app.include_router(sessions.router, prefix="/api/v1")
# app.include_router(reports.router, prefix="/api/v1")
# app.include_router(companies.router, prefix="/api/v1")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": "0.1.0"}
