"""Índices compuestos para los hot paths de listado y ventana de consistency.

Con miles de sesiones por empresa, las queries calientes son:

  - GET /sessions (admin):   WHERE company_id=? ORDER BY started_at DESC, id DESC
                             OFFSET/LIMIT
  - ventana de consistency:  WHERE user_id=? AND status IN (...) AND diucp IS NOT NULL
                             ORDER BY started_at DESC, id DESC LIMIT 10
  - perfil / trend:          WHERE user_id=? (+company_id) ORDER BY started_at ASC

Los índices simples existentes (company_id, user_id) obligan a un sort de
todas las filas del tenant en cada página. Los compuestos (…, started_at, id)
sirven el ORDER BY directamente desde el índice (backward scan para DESC).

El path por token queda cubierto por el UNIQUE existente
uq_session_token_case (token_id como columna líder).

Revision ID: d9f6b4a2c7e0
Revises: c8e5a3b1d9f4
"""
from alembic import op

revision = "d9f6b4a2c7e0"
down_revision = "c8e5a3b1d9f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_sim_sessions_company_started",
        "simulation_sessions",
        ["company_id", "started_at", "id"],
    )
    op.create_index(
        "ix_sim_sessions_user_started",
        "simulation_sessions",
        ["user_id", "started_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_sim_sessions_user_started", table_name="simulation_sessions")
    op.drop_index("ix_sim_sessions_company_started", table_name="simulation_sessions")
