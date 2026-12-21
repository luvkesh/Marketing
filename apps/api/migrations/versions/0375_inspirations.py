"""inspirations and posts the AI team makes

``inspiration``: something a person wants the brand's content to take after (a competitor's
post, an idea from another industry, something trending, a note), as a link, a note or a
picture kept in the media library; or something the app caught (a trend signal, a festival,
a competitor change). ``content_brief.inspiration_ids`` names the inspirations a brief
version must cover; the writer is given each of them. ``auto_post``: a post the AI team
makes for a calendar entry, step after step, with the person who asked (one per entry; its
stage is read from the brief, content and post it leads to).

Revision ID: 0375
Revises: 0237
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0375"
down_revision = "0237"
branch_labels = None
depends_on = None


def _times() -> list[sa.Column[object]]:
    return [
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
    ]


def upgrade() -> None:
    op.create_table(
        "inspiration",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("note", sa.String(1000), nullable=True),
        sa.Column("url", sa.String(2000), nullable=True),
        sa.Column("asset_id", sa.Uuid(), nullable=True),
        sa.Column("caught_ref", sa.String(80), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("data_realm", sa.String(10), nullable=False),
        *_times(),
        sa.CheckConstraint(
            "kind IN ('picture', 'link', 'note')", name=op.f("ck_inspiration_kind_valid")
        ),
        sa.CheckConstraint(
            "source IN ('competitor', 'other_industry', 'trend', 'own', 'other', 'caught')",
            name=op.f("ck_inspiration_source_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'removed')", name=op.f("ck_inspiration_status_valid")
        ),
        sa.CheckConstraint(
            "(kind = 'picture') = (asset_id IS NOT NULL)", name=op.f("ck_inspiration_picture_kept")
        ),
        sa.CheckConstraint(
            "kind <> 'link' OR url IS NOT NULL", name=op.f("ck_inspiration_link_has_url")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_inspiration_realm_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_inspiration_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name=op.f("fk_inspiration_organization_id_brand_id_asset_id_creative_asset"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_inspiration_created_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inspiration")),
    )
    op.create_index(op.f("ix_inspiration_organization_id"), "inspiration", ["organization_id"])
    op.create_index("ix_inspiration_brand", "inspiration", ["brand_id", "created_at"])
    op.create_index(
        "uq_inspiration_caught",
        "inspiration",
        ["brand_id", "caught_ref"],
        unique=True,
        postgresql_where=sa.text("caught_ref IS NOT NULL AND status = 'active'"),
    )
    enable_tenant_rls("inspiration")
    grant_purge("inspiration")
    grant_dml("inspiration", delete=False)

    op.add_column(
        "content_brief",
        sa.Column(
            "inspiration_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_content_brief_inspirations_limited",
        "content_brief",
        "cardinality(inspiration_ids) <= 5",
    )

    op.create_table(
        "auto_post",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("calendar_entry_id", sa.Uuid(), nullable=False),
        sa.Column("started_by", sa.Uuid(), nullable=False),
        sa.Column("data_realm", sa.String(10), nullable=False),
        *_times(),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_auto_post_realm_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_auto_post_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
            name=op.f("fk_auto_post_organization_id_brand_id_calendar_entry_id_calendar_entry"),
        ),
        sa.ForeignKeyConstraint(
            ["started_by"], ["app_user.id"], name=op.f("fk_auto_post_started_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auto_post")),
        sa.UniqueConstraint("calendar_entry_id", name=op.f("uq_auto_post_calendar_entry_id")),
    )
    op.create_index(op.f("ix_auto_post_organization_id"), "auto_post", ["organization_id"])
    op.create_index("ix_auto_post_brand", "auto_post", ["brand_id", "created_at"])
    enable_tenant_rls("auto_post")
    grant_purge("auto_post")
    grant_dml("auto_post", append_only=True)


def downgrade() -> None:
    op.drop_table("auto_post")
    op.drop_constraint("ck_content_brief_inspirations_limited", "content_brief", type_="check")
    op.drop_column("content_brief", "inspiration_ids")
    op.drop_table("inspiration")
