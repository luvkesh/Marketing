"""queries the site's pages compete for, and queries no page fits

``query_page_signal`` (backlog 6.10.3): a query two or more of the site's pages compete for
(``overlap``), or that has impressions but no page in the first 20 results (``gap``),
computed in code from the stored Search Console rows per query and page, naming the query
and its listed pages with their numbers. Only its status changes afterwards (a trigger
keeps the numbers).

A research source may cite one (kind ``query_page_signal``), and an opportunity may be of
kind ``overlap`` or ``gap``, made from one (at most one per signal).

Revision ID: 0127
Revises: 0126
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0127"
down_revision = "0126"
branch_labels = None
depends_on = None

OLD_SOURCE_KINDS = (
    "kind IN ('reference', 'knowledge_document', 'metric_calculation', 'web_page', "
    "'search_query_report', 'trend_signal', 'page_refresh_signal')"
)
SOURCE_KINDS = (
    "kind IN ('reference', 'knowledge_document', 'metric_calculation', 'web_page', "
    "'search_query_report', 'trend_signal', 'page_refresh_signal', 'query_page_signal')"
)
OLD_KINDS = "kind IN ('topic', 'trend', 'refresh')"
KINDS = "kind IN ('topic', 'trend', 'refresh', 'overlap', 'gap')"
STATUS_FIELDS = "ARRAY['status', 'status_reason', 'status_changed_by', 'status_changed_at']"
STATUS_ONLY = f"""
CREATE FUNCTION mos_query_page_signal_status_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF to_jsonb(NEW) - {STATUS_FIELDS} IS DISTINCT FROM to_jsonb(OLD) - {STATUS_FIELDS} THEN
        RAISE EXCEPTION 'a search query signal keeps its numbers; only its status changes'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""
FK_SOURCE = "fk_research_source_organization_id_brand_id_query_page_signal_id_query_page_signal"
FK_OPPORTUNITY = (
    "fk_content_opportunity_organization_id_brand_id_query_page_signal_id_query_page_signal"
)


def upgrade() -> None:
    op.create_table(
        "query_page_signal",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("query", sa.String(length=200), nullable=False),
        sa.Column("window_start", sa.Date(), nullable=False),
        sa.Column("window_end", sa.Date(), nullable=False),
        sa.Column("impressions", sa.BigInteger(), nullable=False),
        sa.Column("clicks", sa.BigInteger(), nullable=False),
        sa.Column("best_position", sa.Numeric(precision=6, scale=1), nullable=True),
        sa.Column("totals", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("pages", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            "source IN ('search_console')", name=op.f("ck_query_page_signal_source_valid")
        ),
        sa.CheckConstraint(
            "kind IN ('overlap', 'gap')", name=op.f("ck_query_page_signal_kind_valid")
        ),
        sa.CheckConstraint(
            "status IN ('new', 'dismissed', 'used')",
            name=op.f("ck_query_page_signal_status_valid"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_query_page_signal_realm_valid"),
        ),
        sa.CheckConstraint(
            "window_start <= window_end", name=op.f("ck_query_page_signal_window_valid")
        ),
        sa.CheckConstraint(
            "impressions >= 0 AND clicks >= 0", name=op.f("ck_query_page_signal_counted")
        ),
        sa.CheckConstraint(
            "jsonb_array_length(pages) >= 1", name=op.f("ck_query_page_signal_names_pages")
        ),
        sa.CheckConstraint(
            "kind <> 'overlap' OR jsonb_array_length(pages) >= 2",
            name=op.f("ck_query_page_signal_overlap_two_pages"),
        ),
        sa.CheckConstraint(
            "status <> 'dismissed' OR status_reason IS NOT NULL",
            name=op.f("ck_query_page_signal_dismissed_why"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_query_page_signal_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "data_source_id"],
            ["data_source.organization_id", "data_source.id"],
            name=op.f("fk_query_page_signal_organization_id_data_source_id_data_source"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_query_page_signal")),
        sa.UniqueConstraint(
            "brand_id",
            "data_source_id",
            "query",
            "window_end",
            name=op.f("uq_query_page_signal_brand_id_data_source_id_query_window_end"),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_query_page_signal_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_query_page_signal_brand",
        "query_page_signal",
        ["brand_id", "status", "window_end"],
        unique=False,
    )
    op.create_index(
        op.f("ix_query_page_signal_organization_id"),
        "query_page_signal",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("query_page_signal")
    grant_purge("query_page_signal")
    grant_dml("query_page_signal", delete=False)
    op.execute(STATUS_ONLY)
    op.execute(
        "CREATE TRIGGER query_page_signal_status_only BEFORE UPDATE ON query_page_signal "
        "FOR EACH ROW EXECUTE FUNCTION mos_query_page_signal_status_only()"
    )

    op.add_column(
        "content_opportunity", sa.Column("query_page_signal_id", sa.Uuid(), nullable=True)
    )
    op.create_index(
        "uq_content_opportunity_query_page",
        "content_opportunity",
        ["query_page_signal_id"],
        unique=True,
        postgresql_where="query_page_signal_id IS NOT NULL",
    )
    op.create_foreign_key(
        op.f(FK_OPPORTUNITY),
        "content_opportunity",
        "query_page_signal",
        ["organization_id", "brand_id", "query_page_signal_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.drop_constraint(
        op.f("ck_content_opportunity_kind_valid"), "content_opportunity", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_content_opportunity_kind_valid"), "content_opportunity", KINDS
    )
    op.create_check_constraint(
        op.f("ck_content_opportunity_query_page_has_signal"),
        "content_opportunity",
        "(kind IN ('overlap', 'gap')) = (query_page_signal_id IS NOT NULL)",
    )

    op.add_column("research_source", sa.Column("query_page_signal_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f(FK_SOURCE),
        "research_source",
        "query_page_signal",
        ["organization_id", "brand_id", "query_page_signal_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(
        op.f("ck_research_source_kind_valid"), "research_source", SOURCE_KINDS
    )
    op.create_check_constraint(
        op.f("ck_research_source_query_page_kind_has_signal"),
        "research_source",
        "(kind = 'query_page_signal') = (query_page_signal_id IS NOT NULL)",
    )


def downgrade() -> None:
    # Their sources may be cited by findings, and their opportunities planned; refuse rather
    # than lose them.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM research_source WHERE kind = 'query_page_signal') "
        "OR EXISTS (SELECT 1 FROM content_opportunity WHERE kind IN ('overlap', 'gap')) THEN "
        "RAISE EXCEPTION 'search query sources or opportunities exist; remove them first'; "
        "END IF; END $$"
    )
    op.drop_constraint(
        op.f("ck_research_source_query_page_kind_has_signal"), "research_source", type_="check"
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(
        op.f("ck_research_source_kind_valid"), "research_source", OLD_SOURCE_KINDS
    )
    op.drop_constraint(op.f(FK_SOURCE), "research_source", type_="foreignkey")
    op.drop_column("research_source", "query_page_signal_id")
    op.drop_constraint(
        op.f("ck_content_opportunity_query_page_has_signal"), "content_opportunity", type_="check"
    )
    op.drop_constraint(
        op.f("ck_content_opportunity_kind_valid"), "content_opportunity", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_content_opportunity_kind_valid"), "content_opportunity", OLD_KINDS
    )
    op.drop_constraint(op.f(FK_OPPORTUNITY), "content_opportunity", type_="foreignkey")
    op.drop_index(
        "uq_content_opportunity_query_page",
        table_name="content_opportunity",
        postgresql_where="query_page_signal_id IS NOT NULL",
    )
    op.drop_column("content_opportunity", "query_page_signal_id")
    op.drop_index(op.f("ix_query_page_signal_organization_id"), table_name="query_page_signal")
    op.drop_index("ix_query_page_signal_brand", table_name="query_page_signal")
    op.drop_table("query_page_signal")
    op.execute("DROP FUNCTION mos_query_page_signal_status_only()")
