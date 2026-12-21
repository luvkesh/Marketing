"""post series: a campaign's run of posts on worked-out days, telling one story

``post_series``: one part of a campaign (a weekly theme, a teaser-clues-reveal build-up,
explainers, a post before each event), with the schedule as asked for, its goal and KPI,
channel and format, and how many posts it planned. Append-only.

``calendar_entry.series_id`` and ``series_number``: the series an entry is part of and its
place in it. Nullable; nothing existing changes.

Revision ID: 0380
Revises: 0325
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0380"
down_revision = "0325"
branch_labels = None
depends_on = None

TABLE = "post_series"
STORIES = ("theme", "build_up", "explainer", "before_events")
SCHEDULES = ("daily", "weekly", "every_n_days", "dates", "events")
REALMS = ("live", "demo", "test")
ENTRY_FK = "fk_calendar_entry_series"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("part", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("story", sa.String(length=20), nullable=False),
        sa.Column("theme", sa.String(length=300), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("schedule_kind", sa.String(length=20), nullable=False),
        sa.Column("schedule", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("channel", sa.String(length=30), nullable=False),
        sa.Column("format", sa.String(length=30), nullable=False),
        sa.Column("objective_id", sa.Uuid(), nullable=False),
        sa.Column("kpi_key", sa.String(length=60), nullable=False),
        sa.Column("post_count", sa.Integer(), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(_in("story", STORIES), name=op.f("ck_post_series_story_valid")),
        sa.CheckConstraint(
            _in("schedule_kind", SCHEDULES), name=op.f("ck_post_series_schedule_valid")
        ),
        sa.CheckConstraint(_in("data_realm", REALMS), name=op.f("ck_post_series_realm_valid")),
        sa.CheckConstraint("part >= 1", name=op.f("ck_post_series_part_positive")),
        sa.CheckConstraint("post_count >= 1", name=op.f("ck_post_series_has_posts")),
        sa.CheckConstraint(
            "jsonb_typeof(schedule) = 'object'", name=op.f("ck_post_series_schedule_is_object")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_post_series_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
            name=op.f("fk_post_series_organization_id_brand_id_campaign_id_campaign"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
            name=op.f("fk_post_series_organization_id_objective_id_business_objective"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_post_series_created_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_post_series")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_post_series_organization_id_brand_id_id"),
        ),
        sa.UniqueConstraint("campaign_id", "part", name=op.f("uq_post_series_campaign_id_part")),
    )
    op.create_index(op.f("ix_post_series_organization_id"), TABLE, ["organization_id"])
    enable_tenant_rls(TABLE)
    grant_dml(TABLE, append_only=True)
    grant_purge(TABLE)

    op.add_column("calendar_entry", sa.Column("series_id", sa.Uuid(), nullable=True))
    op.add_column("calendar_entry", sa.Column("series_number", sa.Integer(), nullable=True))
    op.create_foreign_key(
        ENTRY_FK,
        "calendar_entry",
        TABLE,
        ["organization_id", "brand_id", "series_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_check_constraint(
        op.f("ck_calendar_entry_series_names_its_number"),
        "calendar_entry",
        "(series_id IS NULL) = (series_number IS NULL)",
    )
    op.create_index("ix_calendar_entry_series", "calendar_entry", ["series_id"])


def downgrade() -> None:
    op.drop_index("ix_calendar_entry_series", table_name="calendar_entry")
    op.drop_constraint(
        op.f("ck_calendar_entry_series_names_its_number"), "calendar_entry", type_="check"
    )
    op.drop_constraint(ENTRY_FK, "calendar_entry", type_="foreignkey")
    op.drop_column("calendar_entry", "series_number")
    op.drop_column("calendar_entry", "series_id")
    op.drop_table(TABLE)
