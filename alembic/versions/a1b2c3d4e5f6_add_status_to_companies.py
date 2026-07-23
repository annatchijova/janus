"""Add admin approval/suspension status to companies.

Clerk's organization.created webhook (app/api/v1/webhooks.py) previously
auto-provisioned a Company with is_active=True the instant anyone created
a Clerk org — no approval step, and no working way to suspend one either
(is_active=False was only ever written for a User, never a Company,
despite a comment in stripe_webhook.py claiming "admin must manually
deactivate if needed"). This is the real mechanism: tools/admin.py is the
only writer, gated behind require_super_admin conceptually (it runs
locally with direct DB access — there is deliberately no web admin panel).

is_active is left untouched — vestigial now, not dropped, matching this
codebase's own "nothing is deleted" discipline (see User.is_active, kept
for audit rather than a hard delete on membership removal).

Revision ID: a1b2c3d4e5f6
Revises: d9f6b4a2c7e0
"""
from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "d9f6b4a2c7e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
    )
    op.add_column("companies", sa.Column("status_reason", sa.Text(), nullable=True))
    op.add_column(
        "companies",
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_companies_status",
        "companies",
        "status IN ('pending','active','suspended','rejected')",
    )
    # Existing companies (from before this migration) predate the approval
    # gate entirely — treat them as already-vetted rather than retroactively
    # locking out whoever already signed up. New signups from this point on
    # get the schema default ('pending').
    op.execute("UPDATE companies SET status = 'active' WHERE status = 'pending'")


def downgrade() -> None:
    op.drop_constraint("ck_companies_status", "companies", type_="check")
    op.drop_column("companies", "status_changed_at")
    op.drop_column("companies", "status_reason")
    op.drop_column("companies", "status")
