"""trend pages

From trend to page (backlog 6.9.2): ``trend_page``, the calendar entry that plans a page for
a trend opportunity as a ``website/blog_post`` and the site it is for, with the person who
started it. One per opportunity and per entry; the stage is read from the brief, content,
adaptation and site change it leads to. Rows never change and are never deleted.

Revision ID: 0105
Revises: 0102
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0105"
down_revision = "0102"
branch_labels = None
depends_on = None

TABLE = "trend_page"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("opportunity_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("calendar_entry_id", sa.Uuid(), nullable=False),
        sa.Column("started_by", sa.Uuid(), nullable=False),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_trend_page_realm_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_trend_page_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "opportunity_id"],
            [
                "content_opportunity.organization_id",
                "content_opportunity.brand_id",
                "content_opportunity.id",
            ],
            name=op.f("fk_trend_page_organization_id_brand_id_opportunity_id_content_opportunity"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            name=op.f("fk_trend_page_organization_id_brand_id_site_id_site"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
            name=op.f("fk_trend_page_organization_id_brand_id_calendar_entry_id_calendar_entry"),
        ),
        sa.ForeignKeyConstraint(
            ["started_by"], ["app_user.id"], name=op.f("fk_trend_page_started_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trend_page")),
        sa.UniqueConstraint("opportunity_id", name=op.f("uq_trend_page_opportunity_id")),
        sa.UniqueConstraint("calendar_entry_id", name=op.f("uq_trend_page_calendar_entry_id")),
    )
    op.create_index(op.f("ix_trend_page_organization_id"), TABLE, ["organization_id"])
    op.create_index("ix_trend_page_brand", TABLE, ["brand_id", "created_at"])
    enable_tenant_rls(TABLE)
    grant_purge(TABLE)
    grant_dml(TABLE, append_only=True)


def downgrade() -> None:
    op.drop_table(TABLE)
