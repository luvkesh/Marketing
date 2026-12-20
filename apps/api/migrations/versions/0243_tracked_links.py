"""tracked links and the link page

Backlog P.1.5: ``tracked_link`` (a link to the brand's own page that we tag and count,
optionally shown on the brand's link page) and ``tracked_link_click_day`` (clicks per link
and day). Expand only; no DELETE grant (links are archived).

Revision ID: 0243
Revises: 0242
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0243"
down_revision = "0242"
branch_labels = None
depends_on = None

TABLES = ("tracked_link", "tracked_link_click_day")
PLACEMENTS = "'whatsapp', 'instagram', 'facebook', 'email', 'website', 'poster', 'other'"


def upgrade() -> None:
    op.create_table(
        "tracked_link",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=8), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("placement", sa.String(length=12), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=True),
        sa.Column("on_bio", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_by", sa.Uuid(), nullable=True),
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
            "(status = 'archived') = (archived_at IS NOT NULL)",
            name=op.f("ck_tracked_link_archived_when"),
        ),
        sa.CheckConstraint("code ~ '^[A-Z2-9]+$'", name=op.f("ck_tracked_link_code_format")),
        sa.CheckConstraint("length(name) > 0", name=op.f("ck_tracked_link_name_given")),
        sa.CheckConstraint(
            f"placement IN ({PLACEMENTS})", name=op.f("ck_tracked_link_placement_valid")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived')", name=op.f("ck_tracked_link_status_valid")
        ),
        sa.CheckConstraint("url LIKE 'https://%'", name=op.f("ck_tracked_link_url_https")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
            name=op.f("fk_tracked_link_organization_id_brand_id_campaign_id_campaign"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_tracked_link_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tracked_link")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_tracked_link_organization_id_brand_id_id"),
        ),
        sa.UniqueConstraint(
            "organization_id", "code", name=op.f("uq_tracked_link_organization_id_code")
        ),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_tracked_link_organization_id_id")
        ),
    )
    op.create_index(
        "ix_tracked_link_brand", "tracked_link", ["brand_id", "status", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_tracked_link_organization_id"), "tracked_link", ["organization_id"], unique=False
    )
    op.create_table(
        "tracked_link_click_day",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("link_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("clicks", sa.Integer(), nullable=False),
        sa.CheckConstraint("clicks >= 1", name=op.f("ck_tracked_link_click_day_clicks_counted")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "link_id"],
            ["tracked_link.organization_id", "tracked_link.brand_id", "tracked_link.id"],
            name=op.f("fk_tracked_link_click_day_organization_id_brand_id_link_id_tracked_link"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("link_id", "day", name=op.f("pk_tracked_link_click_day")),
    )
    op.create_index(
        op.f("ix_tracked_link_click_day_organization_id"),
        "tracked_link_click_day",
        ["organization_id"],
        unique=False,
    )
    for table in TABLES:
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_index(
        op.f("ix_tracked_link_click_day_organization_id"), table_name="tracked_link_click_day"
    )
    op.drop_table("tracked_link_click_day")
    op.drop_index(op.f("ix_tracked_link_organization_id"), table_name="tracked_link")
    op.drop_index("ix_tracked_link_brand", table_name="tracked_link")
    op.drop_table("tracked_link")
