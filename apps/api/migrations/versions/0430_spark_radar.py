"""spark radar

``radar_account``, ``radar_video`` and ``radar_hook`` (Spark Radar): public accounts a brand
watches, their videos with the lift worked out in code, and opening lines a person saved.
Videos are deleted when their text is older than the platform allows; hooks can be deleted.

Revision ID: 0430
Revises: 0426
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0430"
down_revision = "0426"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "radar_account",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("handle", sa.String(length=100), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("followers", sa.BigInteger(), nullable=True),
        sa.Column("reads", sa.Integer(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_asked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_problem", sa.String(length=300), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_radar_account_realm_valid")
        ),
        sa.CheckConstraint(
            "platform IN ('instagram', 'youtube')", name=op.f("ck_radar_account_platform_valid")
        ),
        sa.CheckConstraint(
            "source IN ('person', 'creator', 'competitor')",
            name=op.f("ck_radar_account_source_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused')", name=op.f("ck_radar_account_status_valid")
        ),
        sa.CheckConstraint(
            "followers IS NULL OR followers >= 0",
            name=op.f("ck_radar_account_followers_not_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_radar_account_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_radar_account_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_radar_account")),
        sa.UniqueConstraint(
            "brand_id", "platform", "handle", name=op.f("uq_radar_account_brand_id_platform_handle")
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_radar_account_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_radar_account_organization_id"), "radar_account", ["organization_id"], unique=False
    )
    op.create_table(
        "radar_video",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("external_id", sa.String(length=100), nullable=False),
        sa.Column("permalink", sa.String(length=500), nullable=True),
        sa.Column("thumbnail_url", sa.String(length=2000), nullable=True),
        sa.Column("opening_line", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("views", sa.BigInteger(), nullable=True),
        sa.Column("likes", sa.BigInteger(), nullable=True),
        sa.Column("comments", sa.BigInteger(), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lift", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("baseline_views", sa.BigInteger(), nullable=True),
        sa.Column("lift_reason", sa.String(length=200), nullable=True),
        sa.Column("lift_rule", sa.String(length=40), nullable=False),
        sa.Column("standout", sa.Boolean(), nullable=False),
        sa.Column("why", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_radar_video_realm_valid")
        ),
        sa.CheckConstraint(
            "kind IN ('reel', 'short', 'long', 'video')", name=op.f("ck_radar_video_kind_valid")
        ),
        sa.CheckConstraint(
            "status IN ('new', 'kept', 'dismissed')", name=op.f("ck_radar_video_status_valid")
        ),
        sa.CheckConstraint(
            "(lift IS NULL) <> (lift_reason IS NULL)", name=op.f("ck_radar_video_lift_or_reason")
        ),
        sa.CheckConstraint(
            "(views IS NULL OR views >= 0) AND (likes IS NULL OR likes >= 0) AND (comments IS NULL OR comments >= 0) AND (duration_seconds IS NULL OR duration_seconds >= 0)",
            name=op.f("ck_radar_video_counts_not_negative"),
        ),
        sa.CheckConstraint(
            "NOT standout OR lift IS NOT NULL", name=op.f("ck_radar_video_standout_has_lift")
        ),
        sa.CheckConstraint(
            "lift IS NULL OR lift >= 0", name=op.f("ck_radar_video_lift_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "account_id"],
            ["radar_account.organization_id", "radar_account.brand_id", "radar_account.id"],
            name=op.f("fk_radar_video_organization_id_brand_id_account_id_radar_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_radar_video_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_radar_video")),
        sa.UniqueConstraint(
            "account_id", "external_id", name=op.f("uq_radar_video_account_id_external_id")
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_radar_video_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_radar_video_brand_standout",
        "radar_video",
        ["brand_id", "standout", "lift"],
        unique=False,
    )
    op.create_index(
        op.f("ix_radar_video_organization_id"), "radar_video", ["organization_id"], unique=False
    )
    op.create_table(
        "radar_hook",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.String(length=80), nullable=False),
        sa.Column("pattern", sa.String(length=80), nullable=False),
        sa.Column("pattern_rule", sa.String(length=40), nullable=False),
        sa.Column("video_id", sa.Uuid(), nullable=True),
        sa.Column("came_from", sa.String(length=200), nullable=False),
        sa.Column("uses", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(text) BETWEEN 3 AND 80", name=op.f("ck_radar_hook_text_length")
        ),
        sa.CheckConstraint("uses >= 0", name=op.f("ck_radar_hook_uses_not_negative")),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_radar_hook_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_radar_hook_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["video_id"],
            ["radar_video.id"],
            name=op.f("fk_radar_hook_video_id_radar_video"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_radar_hook")),
        sa.UniqueConstraint("brand_id", "text", name=op.f("uq_radar_hook_brand_id_text")),
    )
    op.create_index(
        "ix_radar_hook_brand_created", "radar_hook", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_radar_hook_organization_id"), "radar_hook", ["organization_id"], unique=False
    )
    for table in ("radar_account", "radar_video", "radar_hook"):
        enable_tenant_rls(table)
        grant_purge(table)
    grant_dml("radar_account", delete=False)
    grant_dml("radar_video")
    grant_dml("radar_hook")


def downgrade() -> None:
    op.drop_table("radar_hook")
    op.drop_table("radar_video")
    op.drop_table("radar_account")
