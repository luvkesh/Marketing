"""research site reads

An owner can have the brand's own website read into research (backlog 3.2.1): they confirm
the domain, and the worker reads robots.txt and the sitemaps and captures at most 50 of the
site's pages, one at a time, as web page sources. ``research_site_read`` records each read;
its pages are ``research_capture`` rows naming it. At most one read per brand runs at a time.

Revision ID: 0050
Revises: 0049
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None

OPEN = "status IN ('requested', 'reading')"


def upgrade() -> None:
    op.create_table(
        "research_site_read",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("domain", sa.String(length=253), nullable=False),
        sa.Column("max_pages", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("detail", sa.String(length=500), nullable=True),
        sa.Column("sitemaps", postgresql.ARRAY(sa.String(length=2000)), nullable=False),
        sa.Column("pages_listed", sa.Integer(), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            f"({OPEN}) = (finished_at IS NULL)",
            name=op.f("ck_research_site_read_finished_when_done"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_research_site_read_failure_has_reason"),
        ),
        sa.CheckConstraint(
            "max_pages BETWEEN 1 AND 50", name=op.f("ck_research_site_read_max_pages_valid")
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'reading', 'read', 'failed')",
            name=op.f("ck_research_site_read_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_research_site_read_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_site_read")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_research_site_read_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_research_site_read_brand",
        "research_site_read",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_site_read_organization_id"),
        "research_site_read",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_research_site_read_open",
        "research_site_read",
        ["organization_id", "brand_id"],
        unique=True,
        postgresql_where=sa.text(OPEN),
    )
    enable_tenant_rls("research_site_read")
    grant_purge("research_site_read")
    # A read moves on (requested → reading → read, or failed) and is never deleted.
    grant_dml("research_site_read", delete=False)

    op.add_column("research_capture", sa.Column("site_read_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_research_capture_organization_id_brand_id_site_read_id_research_site_read"),
        "research_capture",
        "research_site_read",
        ["organization_id", "brand_id", "site_read_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_index(
        "ix_research_capture_site_read",
        "research_capture",
        ["site_read_id"],
        unique=False,
        postgresql_where=sa.text("site_read_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_research_capture_site_read",
        table_name="research_capture",
        postgresql_where=sa.text("site_read_id IS NOT NULL"),
    )
    op.drop_constraint(
        op.f("fk_research_capture_organization_id_brand_id_site_read_id_research_site_read"),
        "research_capture",
        type_="foreignkey",
    )
    # The captured pages stay as sources; only their link to the read goes.
    op.drop_column("research_capture", "site_read_id")
    op.drop_index(
        "uq_research_site_read_open",
        table_name="research_site_read",
        postgresql_where=sa.text(OPEN),
    )
    op.drop_index(op.f("ix_research_site_read_organization_id"), table_name="research_site_read")
    op.drop_index("ix_research_site_read_brand", table_name="research_site_read")
    op.drop_table("research_site_read")
