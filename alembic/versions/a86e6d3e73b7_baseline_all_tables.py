"""baseline_all_tables

Revision ID: a86e6d3e73b7
Revises:
Create Date: 2026-06-23

Baseline migration — creates the full Janus schema from scratch.
Tables: companies, users, simulation_sessions, session_events, event_audit_logs.

Schema rules enforced here:
- No Float columns anywhere. Scores use NUMERIC(28, 10).
- All UUID primary keys.
- Naming convention from base.py (ix_/uq_/ck_/fk_/pk_).
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a86e6d3e73b7"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # companies
    # ------------------------------------------------------------------
    op.create_table(
        "companies",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("clerk_org_id", sa.String(128), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("slug", sa.String(128), nullable=False),
        sa.Column("seats_purchased", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("seats_active", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("default_locale", sa.String(8), nullable=False, server_default="es"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_companies")),
        sa.UniqueConstraint("clerk_org_id", name=op.f("uq_companies_clerk_org_id")),
        sa.UniqueConstraint("slug", name=op.f("uq_companies_slug")),
    )

    # ------------------------------------------------------------------
    # users
    # ------------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("clerk_user_id", sa.String(128), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("locale", sa.String(8), nullable=False, server_default="es"),
        sa.Column(
            "cognitive_profile",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_users_company_id_companies"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("clerk_user_id", name=op.f("uq_users_clerk_user_id")),
    )

    # ------------------------------------------------------------------
    # simulation_sessions
    # ------------------------------------------------------------------
    op.create_table(
        "simulation_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("case_id", sa.String(64), nullable=False),
        sa.Column("case_hash", sa.String(64), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "in_progress", "completed", "abandoned",
                "created", "active", "submitted", "scored", "reported",
                name="sessionstatus",
            ),
            nullable=False,
            server_default="in_progress",
        ),
        sa.Column(
            "decision_path",
            sa.Enum("A", "B", "C", "D", "E", "F", "G", "NONE", name="decisionpath"),
            nullable=False,
            server_default="NONE",
        ),
        # Timing (integer ms, never float)
        sa.Column("time_to_first_action_ms", sa.Integer(), nullable=True),
        sa.Column("time_to_decision_ms", sa.Integer(), nullable=True),
        sa.Column("total_duration_ms", sa.Integer(), nullable=True),
        sa.Column("decision_changes", sa.Integer(), nullable=False, server_default="0"),
        # DIUCP axes — NUMERIC(28,10), never float
        sa.Column("verification_depth", sa.Integer(), nullable=True),
        sa.Column("action_safety", sa.Integer(), nullable=True),
        sa.Column("context_sensitivity", sa.Numeric(precision=28, scale=10), nullable=True),
        sa.Column("behavioral_consistency", sa.Numeric(precision=28, scale=10), nullable=True),
        sa.Column("silent_system_failure", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("diucp", sa.Numeric(precision=28, scale=10), nullable=True),
        sa.Column(
            "behavioral_profile",
            sa.Enum(
                "COMPROMETIDO", "VERIFICA", "CORRECTO_SILENCIOSO",
                "SOBRE_REACCION", "PARALISIS_OPERACIONAL", "ACCION_NO_VERIFICADA",
                name="behavioralprofile",
            ),
            nullable=True,
        ),
        # Semiotic analysis
        sa.Column(
            "vectors_detected",
            postgresql.ARRAY(sa.String()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "caie_fractures",
            postgresql.ARRAY(sa.String()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("behavioral_deviation", sa.Numeric(precision=28, scale=10), nullable=True),
        # Derived telemetry
        sa.Column("path_entropy", sa.Numeric(precision=28, scale=10), nullable=True),
        sa.Column("hesitation_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("channel_switch_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("context_retrievals", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("decoy_interaction", sa.Boolean(), nullable=False, server_default="false"),
        # Temporal/cognitive context
        sa.Column("cognitive_load_context", sa.String(64), nullable=True),
        # Idempotency (Fase 1)
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        # Audit trail
        sa.Column("trace_hash", sa.String(64), nullable=True),
        sa.Column("engine_version", sa.String(32), nullable=True),
        sa.Column("trace_version", sa.Integer(), nullable=False, server_default="1"),
        # Report
        sa.Column("locale", sa.String(8), nullable=False, server_default="es"),
        sa.Column("report_individual", sa.Text(), nullable=True),
        sa.Column("report_generated_at", sa.DateTime(timezone=True), nullable=True),
        # Timestamps
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_simulation_sessions_user_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_simulation_sessions_company_id_companies"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_sessions")),
    )
    op.create_index(
        op.f("ix_simulation_sessions_idempotency_key"),
        "simulation_sessions",
        ["idempotency_key"],
    )
    op.create_index(
        op.f("ix_simulation_sessions_company_id"),
        "simulation_sessions",
        ["company_id"],
    )
    op.create_index(
        op.f("ix_simulation_sessions_user_id"),
        "simulation_sessions",
        ["user_id"],
    )

    # ------------------------------------------------------------------
    # session_events
    # ------------------------------------------------------------------
    op.create_table(
        "session_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "event_type",
            sa.Enum(
                "decision_submit", "decision_change",
                "context_retrieval", "verify_external", "inspect_headers", "open_ticket",
                "hover_link", "hover_sender", "hover_attachment",
                "click_link", "channel_switch", "abandon_session", "silent_close",
                "decoy_interaction", "scroll",
                name="eventtype",
            ),
            nullable=False,
        ),
        sa.Column("offset_ms", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["simulation_sessions.id"],
            name=op.f("fk_session_events_session_id_simulation_sessions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session_events")),
    )
    op.create_index(
        op.f("ix_session_events_session_id"),
        "session_events",
        ["session_id"],
    )

    # ------------------------------------------------------------------
    # event_audit_logs (Fase 2 — Observabilidad)
    # ------------------------------------------------------------------
    op.create_table(
        "event_audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_index", sa.Integer(), nullable=False),
        sa.Column("raw_event_type", sa.String(128), nullable=False),
        sa.Column("normalized_event_type", sa.String(64), nullable=True),
        sa.Column(
            "normalization_status",
            sa.Enum("normalized", "passthrough", "dropped", name="normalizationstatus"),
            nullable=False,
        ),
        sa.Column(
            "payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("offset_ms", sa.Integer(), nullable=False),
        sa.Column("context_snapshot_hash", sa.String(64), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["simulation_sessions.id"],
            name=op.f("fk_event_audit_logs_session_id_simulation_sessions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_audit_logs")),
    )
    op.create_index(
        op.f("ix_event_audit_logs_session_id"),
        "event_audit_logs",
        ["session_id"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_event_audit_logs_session_id"), table_name="event_audit_logs")
    op.drop_table("event_audit_logs")

    op.drop_index(op.f("ix_session_events_session_id"), table_name="session_events")
    op.drop_table("session_events")

    op.drop_index(op.f("ix_simulation_sessions_user_id"), table_name="simulation_sessions")
    op.drop_index(op.f("ix_simulation_sessions_company_id"), table_name="simulation_sessions")
    op.drop_index(
        op.f("ix_simulation_sessions_idempotency_key"), table_name="simulation_sessions"
    )
    op.drop_table("simulation_sessions")

    op.drop_table("users")
    op.drop_table("companies")

    # Drop enums
    for name in (
        "normalizationstatus",
        "eventtype",
        "behavioralprofile",
        "decisionpath",
        "sessionstatus",
    ):
        sa.Enum(name=name).drop(op.get_bind(), checkfirst=True)
