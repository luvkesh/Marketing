"""plans and organization plans

``plan`` (backlog 9.2.2): the platform's catalogue of plans and their limits (seats, brands,
monthly AI spend in minor units, posts a month); a limit left empty is no limit. Not tenant
data: the app reads it, the platform role adds to it, nobody changes a plan. Seeded with
``unlimited`` (no limits), the plan of every organization that has none, so nothing changes
for organizations until an operator assigns a plan.

``organization_plan``: append-only assignments (newest wins), tenant RLS; the app reads
them, the platform role adds them within one organization's scope. Expand only.

Revision ID: 0120
Revises: 0115
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_purge, grant_read

revision = "0120"
down_revision = "0115"
branch_labels = None
depends_on = None

PLATFORM_ROLE = "mos_platform"


def upgrade() -> None:
    op.create_table(
        "plan",
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("seats", sa.Integer(), nullable=True),
        sa.Column("brands", sa.Integer(), nullable=True),
        sa.Column("ai_spend_month_minor", sa.BigInteger(), nullable=True),
        sa.Column("ai_currency", sa.String(length=3), nullable=False),
        sa.Column("posts_month", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.String(length=320), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("key ~ '^[a-z][a-z0-9_]+$'", name=op.f("ck_plan_key_format")),
        sa.CheckConstraint("seats IS NULL OR seats >= 1", name=op.f("ck_plan_seats_positive")),
        sa.CheckConstraint("brands IS NULL OR brands >= 1", name=op.f("ck_plan_brands_positive")),
        sa.CheckConstraint(
            "ai_spend_month_minor IS NULL OR ai_spend_month_minor >= 0",
            name=op.f("ck_plan_ai_spend_positive"),
        ),
        sa.CheckConstraint(
            "posts_month IS NULL OR posts_month >= 0", name=op.f("ck_plan_posts_positive")
        ),
        sa.CheckConstraint("ai_currency ~ '^[A-Z]{3}$'", name=op.f("ck_plan_currency_format")),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_plan")),
    )
    op.execute(
        "INSERT INTO plan (key, name, ai_currency, created_by) "
        "VALUES ('unlimited', 'Unlimited', 'USD', 'migration 0120')"
    )
    grant_read("plan")
    op.execute(f"GRANT SELECT, INSERT ON plan TO {PLATFORM_ROLE}")

    op.create_table(
        "organization_plan",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("plan_key", sa.String(length=40), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("set_by", sa.String(length=320), nullable=False),
        sa.Column(
            "set_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["plan_key"], ["plan.key"], name=op.f("fk_organization_plan_plan_key_plan")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_plan")),
    )
    op.create_index(
        op.f("ix_organization_plan_organization_id"), "organization_plan", ["organization_id"]
    )
    enable_tenant_rls("organization_plan")
    grant_purge("organization_plan")
    grant_read("organization_plan")
    op.execute(f"GRANT SELECT, INSERT ON organization_plan TO {PLATFORM_ROLE}")


def downgrade() -> None:
    op.drop_table("organization_plan")
    op.drop_table("plan")
