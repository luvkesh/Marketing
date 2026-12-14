"""search terms and query reports

Backlog 3.1.6, part 2. ``search_term`` keeps a brand's search terms: a Search Console query
containing one, as whole words, is branded. A term is archived, never deleted, and at most
one active row exists per term and brand. ``search_query_report`` keeps per-query totals
over a period, computed by measurement from the stored query observations with the terms of
the moment, and their hash; reports are append-only. Research can cite a report as a
``search_query_report`` source.

Revision ID: 0048
Revises: 0047
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None

KINDS = (
    "kind IN ('reference', 'knowledge_document', 'metric_calculation', 'web_page', "
    "'search_query_report')"
)
OLD_KINDS = "kind IN ('reference', 'knowledge_document', 'metric_calculation', 'web_page')"


def upgrade() -> None:
    op.create_table(
        "search_term",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("term", sa.String(length=100), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(archived_at IS NULL) = (archived_by IS NULL)",
            name=op.f("ck_search_term_archived_has_who"),
        ),
        sa.CheckConstraint(
            "char_length(term) BETWEEN 2 AND 100", name=op.f("ck_search_term_term_length")
        ),
        sa.ForeignKeyConstraint(
            ["archived_by"], ["app_user.id"], name=op.f("fk_search_term_archived_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_search_term_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_search_term_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_term")),
    )
    op.create_index(
        op.f("ix_search_term_organization_id"), "search_term", ["organization_id"], unique=False
    )
    op.create_index(
        "uq_search_term_active",
        "search_term",
        ["brand_id", "term"],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    enable_tenant_rls("search_term")
    grant_purge("search_term")
    # Removing a term archives it.
    grant_dml("search_term", delete=False)

    op.create_table(
        "search_query_report",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("terms", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rows", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("totals", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("days_with_data", sa.Integer(), nullable=False),
        sa.Column("source_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("provisional", sa.Boolean(), nullable=False),
        sa.Column("notes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("computed_by_type", sa.String(length=20), nullable=False),
        sa.Column("computed_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "content_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_search_query_report_hash_hex")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_search_query_report_realm_valid"),
        ),
        sa.CheckConstraint(
            "period_end >= period_start", name=op.f("ck_search_query_report_period_order")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_search_query_report_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "data_source_id"],
            ["data_source.organization_id", "data_source.id"],
            name=op.f("fk_search_query_report_organization_id_data_source_id_data_source"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_query_report")),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_search_query_report_organization_id_id")
        ),
    )
    op.create_index(
        "ix_search_query_report_brand",
        "search_query_report",
        ["brand_id", "computed_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_search_query_report_organization_id"),
        "search_query_report",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("search_query_report")
    grant_purge("search_query_report")
    grant_dml("search_query_report", append_only=True)

    op.add_column("research_source", sa.Column("search_query_report_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_research_source_organization_id_search_query_report_id_search_query_report"),
        "research_source",
        "search_query_report",
        ["organization_id", "search_query_report_id"],
        ["organization_id", "id"],
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(op.f("ck_research_source_kind_valid"), "research_source", KINDS)
    op.create_check_constraint(
        op.f("ck_research_source_query_kind_has_report"),
        "research_source",
        "(kind = 'search_query_report') = (search_query_report_id IS NOT NULL)",
    )


def downgrade() -> None:
    # Query report sources may be cited by findings; refuse rather than lose them.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM research_source "
        "WHERE kind = 'search_query_report') THEN RAISE EXCEPTION "
        "'search query research sources exist; remove them first'; END IF; END $$"
    )
    op.drop_constraint(
        op.f("ck_research_source_query_kind_has_report"), "research_source", type_="check"
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(op.f("ck_research_source_kind_valid"), "research_source", OLD_KINDS)
    op.drop_constraint(
        op.f("fk_research_source_organization_id_search_query_report_id_search_query_report"),
        "research_source",
        type_="foreignkey",
    )
    op.drop_column("research_source", "search_query_report_id")
    op.drop_index(op.f("ix_search_query_report_organization_id"), table_name="search_query_report")
    op.drop_index("ix_search_query_report_brand", table_name="search_query_report")
    op.drop_table("search_query_report")
    op.drop_index(
        "uq_search_term_active",
        table_name="search_term",
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.drop_index(op.f("ix_search_term_organization_id"), table_name="search_term")
    op.drop_table("search_term")
