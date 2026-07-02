"""add_company_id_to_assignments

Revision ID: d6e3c7f90a15
Revises: c5e2b9f31f42
Create Date: 2026-06-30

Multi-tenancy: cada assignment pertenece a una empresa (Company).
La columna es nullable en DB para soportar la migración de datos existentes
sin downtime. La capa de aplicación la trata como requerida — require_org_admin
siempre popula company_id al crear assignments vía la API.

Para entornos de producción con datos existentes:
    UPDATE assignments SET company_id = '<default_company_uuid>' WHERE company_id IS NULL;
    ALTER TABLE assignments ALTER COLUMN company_id SET NOT NULL;
(hacer en una migración posterior una vez que todos los rows estén poblados)
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d6e3c7f90a15"
down_revision = "c5e2b9f31f42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "assignments",
        sa.Column(
            "company_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("companies.id", name="fk_assignments_company_id"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_assignments_company_id",
        "assignments",
        ["company_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_assignments_company_id", table_name="assignments")
    op.drop_column("assignments", "company_id")
