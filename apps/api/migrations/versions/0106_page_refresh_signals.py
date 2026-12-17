"""page refresh proposals

``page_refresh_signal`` (backlog 6.10.2): a page that lost search clicks or position over 28
days, computed in code from the stored Search Console page numbers, with both windows'
values; a change that cannot be computed is NULL with the reason, never 0. Only its status
changes afterwards (a trigger keeps the numbers).

A research source may cite a page refresh proposal (kind ``page_refresh_signal``), and an
opportunity may be of kind ``refresh``, made from one proposal (at most one per proposal).

Revision ID: 0106
Revises: 0105
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0106"
down_revision = "0105"
branch_labels = None
depends_on = None

OLD_SOURCE_KINDS = (
    "kind IN ('reference', 'knowledge_document', 'metric_calculation', 'web_page', "
    "'search_query_report', 'trend_signal')"
)
SOURCE_KINDS = (
    "kind IN ('reference', 'knowledge_document', 'metric_calculation', 'web_page', "
    "'search_query_report', 'trend_signal', 'page_refresh_signal')"
)
OLD_KINDS = "kind IN ('topic', 'trend')"
KINDS = "kind IN ('topic', 'trend', 'refresh')"
STATUS_FIELDS = "ARRAY['status', 'status_reason', 'status_changed_by', 'status_changed_at']"
STATUS_ONLY = f"""
CREATE FUNCTION mos_page_refresh_signal_status_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF to_jsonb(NEW) - {STATUS_FIELDS} IS DISTINCT FROM to_jsonb(OLD) - {STATUS_FIELDS} THEN
        RAISE EXCEPTION 'a page refresh proposal keeps its numbers; only its status changes'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""
FK_SOURCE = "fk_research_source_organization_id_brand_id_page_refresh_signal_id_page_refresh_signal"
FK_OPPORTUNITY = (
    "fk_content_opportunity_organization_id_brand_id_page_refresh_signal_id_page_refresh_signal"
)


def upgrade() -> None:
    op.create_table(
        "page_refresh_signal",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(length=200), nullable=False),
        sa.Column("clicks_lost", sa.Boolean(), nullable=False),
        sa.Column("position_lost", sa.Boolean(), nullable=False),
        sa.Column("current_start", sa.Date(), nullable=False),
        sa.Column("current_end", sa.Date(), nullable=False),
        sa.Column("previous_start", sa.Date(), nullable=False),
        sa.Column("previous_end", sa.Date(), nullable=False),
        sa.Column("clicks_before", sa.BigInteger(), nullable=False),
        sa.Column("clicks_after", sa.BigInteger(), nullable=False),
        sa.Column("impressions_before", sa.BigInteger(), nullable=True),
        sa.Column("impressions_after", sa.BigInteger(), nullable=True),
        sa.Column("position_before", sa.Numeric(precision=6, scale=1), nullable=True),
        sa.Column("position_after", sa.Numeric(precision=6, scale=1), nullable=True),
        sa.Column("click_change", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("click_change_reason", sa.String(length=40), nullable=True),
        sa.Column("position_change", sa.Numeric(precision=6, scale=1), nullable=True),
        sa.Column("position_change_reason", sa.String(length=40), nullable=True),
        sa.Column("values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("provisional", sa.Boolean(), nullable=False),
        sa.Column("methodology", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("status_reason", sa.String(length=500), nullable=True),
        sa.Column("status_changed_by", sa.Uuid(), nullable=True),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "source IN ('search_console')", name=op.f("ck_page_refresh_signal_source_valid")
        ),
        sa.CheckConstraint(
            "status IN ('new', 'dismissed', 'used')",
            name=op.f("ck_page_refresh_signal_status_valid"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_page_refresh_signal_realm_valid"),
        ),
        sa.CheckConstraint(
            "current_end - current_start = previous_end - previous_start "
            "AND previous_end < current_start AND current_start <= current_end",
            name=op.f("ck_page_refresh_signal_windows_valid"),
        ),
        sa.CheckConstraint(
            "clicks_lost OR position_lost", name=op.f("ck_page_refresh_signal_lost_something")
        ),
        sa.CheckConstraint(
            "clicks_before >= 0 AND clicks_after >= 0",
            name=op.f("ck_page_refresh_signal_clicks_counted"),
        ),
        sa.CheckConstraint(
            "(click_change IS NULL) = (click_change_reason IS NOT NULL)",
            name=op.f("ck_page_refresh_signal_click_change_or_why"),
        ),
        sa.CheckConstraint(
            "(position_change IS NULL) = (position_change_reason IS NOT NULL)",
            name=op.f("ck_page_refresh_signal_position_change_or_why"),
        ),
        sa.CheckConstraint(
            "NOT clicks_lost OR click_change < 0",
            name=op.f("ck_page_refresh_signal_clicks_lost_fell"),
        ),
        sa.CheckConstraint(
            "NOT position_lost OR position_change > 0",
            name=op.f("ck_page_refresh_signal_position_lost_worse"),
        ),
        sa.CheckConstraint(
            "status <> 'dismissed' OR status_reason IS NOT NULL",
            name=op.f("ck_page_refresh_signal_dismissed_why"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_page_refresh_signal_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "data_source_id"],
            ["data_source.organization_id", "data_source.id"],
            name=op.f("fk_page_refresh_signal_organization_id_data_source_id_data_source"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_page_refresh_signal")),
        sa.UniqueConstraint(
            "brand_id",
            "data_source_id",
            "url",
            "current_end",
            name=op.f("uq_page_refresh_signal_brand_id_data_source_id_url_current_end"),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_page_refresh_signal_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_page_refresh_signal_brand",
        "page_refresh_signal",
        ["brand_id", "status", "current_end"],
        unique=False,
    )
    op.create_index(
        op.f("ix_page_refresh_signal_organization_id"),
        "page_refresh_signal",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("page_refresh_signal")
    grant_purge("page_refresh_signal")
    grant_dml("page_refresh_signal", delete=False)
    op.execute(STATUS_ONLY)
    op.execute(
        "CREATE TRIGGER page_refresh_signal_status_only BEFORE UPDATE ON page_refresh_signal "
        "FOR EACH ROW EXECUTE FUNCTION mos_page_refresh_signal_status_only()"
    )

    op.add_column(
        "content_opportunity", sa.Column("page_refresh_signal_id", sa.Uuid(), nullable=True)
    )
    op.create_index(
        "uq_content_opportunity_refresh",
        "content_opportunity",
        ["page_refresh_signal_id"],
        unique=True,
        postgresql_where="page_refresh_signal_id IS NOT NULL",
    )
    op.create_foreign_key(
        op.f(FK_OPPORTUNITY),
        "content_opportunity",
        "page_refresh_signal",
        ["organization_id", "brand_id", "page_refresh_signal_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.drop_constraint(
        op.f("ck_content_opportunity_kind_valid"), "content_opportunity", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_content_opportunity_kind_valid"), "content_opportunity", KINDS
    )
    op.create_check_constraint(
        op.f("ck_content_opportunity_refresh_has_signal"),
        "content_opportunity",
        "(kind = 'refresh') = (page_refresh_signal_id IS NOT NULL)",
    )

    op.add_column("research_source", sa.Column("page_refresh_signal_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f(FK_SOURCE),
        "research_source",
        "page_refresh_signal",
        ["organization_id", "brand_id", "page_refresh_signal_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(
        op.f("ck_research_source_kind_valid"), "research_source", SOURCE_KINDS
    )
    op.create_check_constraint(
        op.f("ck_research_source_refresh_kind_has_signal"),
        "research_source",
        "(kind = 'page_refresh_signal') = (page_refresh_signal_id IS NOT NULL)",
    )


def downgrade() -> None:
    # Refresh sources may be cited by findings, and refresh opportunities planned; refuse
    # rather than lose them.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM research_source WHERE kind = 'page_refresh_signal') "
        "OR EXISTS (SELECT 1 FROM content_opportunity WHERE kind = 'refresh') THEN "
        "RAISE EXCEPTION 'page refresh sources or opportunities exist; remove them first'; "
        "END IF; END $$"
    )
    op.drop_constraint(
        op.f("ck_research_source_refresh_kind_has_signal"), "research_source", type_="check"
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(
        op.f("ck_research_source_kind_valid"), "research_source", OLD_SOURCE_KINDS
    )
    op.drop_constraint(op.f(FK_SOURCE), "research_source", type_="foreignkey")
    op.drop_column("research_source", "page_refresh_signal_id")
    op.drop_constraint(
        op.f("ck_content_opportunity_refresh_has_signal"), "content_opportunity", type_="check"
    )
    op.drop_constraint(
        op.f("ck_content_opportunity_kind_valid"), "content_opportunity", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_content_opportunity_kind_valid"), "content_opportunity", OLD_KINDS
    )
    op.drop_constraint(op.f(FK_OPPORTUNITY), "content_opportunity", type_="foreignkey")
    op.drop_index(
        "uq_content_opportunity_refresh",
        table_name="content_opportunity",
        postgresql_where="page_refresh_signal_id IS NOT NULL",
    )
    op.drop_column("content_opportunity", "page_refresh_signal_id")
    op.drop_index(op.f("ix_page_refresh_signal_organization_id"), table_name="page_refresh_signal")
    op.drop_index("ix_page_refresh_signal_brand", table_name="page_refresh_signal")
    op.drop_table("page_refresh_signal")
    op.execute("DROP FUNCTION mos_page_refresh_signal_status_only()")
