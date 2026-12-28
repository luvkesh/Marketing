"""daily grow email

The Daily Grow by email (a person's own morning email of the brand's page): the scheduled
task kind ``daily_grow``, and ``daily_grow_notice``, one row per person, brand and morning
with the gateway request that allowed it and how the send ended. The unique key makes a
second email for the same person and morning impossible. Expand only: a new table, dropped
on downgrade; going back puts the old kind check on again as NOT VALID, so tasks of the new
kind stay as they are (no data loss).

Revision ID: 0436
Revises: 0435
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0436"
down_revision = "0435"
branch_labels = None
depends_on = None

_KINDS = (
    "'results_report', 'trend_check', 'research_question', 'weekly_review', "
    "'approval_digest', 'ai_search_check'"
)


def upgrade() -> None:
    op.create_table(
        "daily_grow_notice",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("provider_ref", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'sent', 'failed', 'unknown', 'skipped')",
            name=op.f("ck_daily_grow_notice_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_daily_grow_notice_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_daily_grow_notice_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_daily_grow_notice")),
        sa.UniqueConstraint(
            "brand_id", "user_id", "day", name=op.f("uq_daily_grow_notice_brand_id_user_id_day")
        ),
    )
    op.create_index(
        op.f("ix_daily_grow_notice_organization_id"), "daily_grow_notice", ["organization_id"]
    )
    op.create_index(
        "ix_daily_grow_notice_org_created", "daily_grow_notice", ["organization_id", "created_at"]
    )
    enable_tenant_rls("daily_grow_notice")
    grant_purge("daily_grow_notice")
    grant_dml("daily_grow_notice", delete=False)
    op.drop_constraint(op.f("ck_scheduled_task_kind_valid"), "scheduled_task", type_="check")
    op.create_check_constraint(
        op.f("ck_scheduled_task_kind_valid"),
        "scheduled_task",
        f"kind IN ({_KINDS}, 'daily_grow')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_scheduled_task_kind_valid"), "scheduled_task", type_="check")
    op.execute(
        "ALTER TABLE scheduled_task ADD CONSTRAINT ck_scheduled_task_kind_valid CHECK "
        f"(kind IN ({_KINDS})) NOT VALID"
    )
    op.drop_table("daily_grow_notice")
