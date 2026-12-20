"""photo posts

A post from a picture (Snap a photo, get a post; backlog S.4): ``photo_post``, the calendar
entry that plans a post for one stored picture, with the person who started it. One per
entry; the stage is read from the brief, content and adaptation it leads to. Rows never
change and are never deleted.

Revision ID: 0225
Revises: 0220
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0225"
down_revision = "0220"
branch_labels = None
depends_on = None

TABLE = "photo_post"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("asset_version_id", sa.Uuid(), nullable=False),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_photo_post_realm_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_photo_post_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_version_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
            name=op.f("fk_photo_post_organization_id_brand_id_asset_version_id_asset_version"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
            name=op.f("fk_photo_post_organization_id_brand_id_calendar_entry_id_calendar_entry"),
        ),
        sa.ForeignKeyConstraint(
            ["started_by"], ["app_user.id"], name=op.f("fk_photo_post_started_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_photo_post")),
        sa.UniqueConstraint("calendar_entry_id", name=op.f("uq_photo_post_calendar_entry_id")),
    )
    op.create_index(op.f("ix_photo_post_organization_id"), TABLE, ["organization_id"])
    op.create_index("ix_photo_post_brand", TABLE, ["brand_id", "created_at"])
    enable_tenant_rls(TABLE)
    grant_purge(TABLE)
    grant_dml(TABLE, append_only=True)


def downgrade() -> None:
    op.drop_table(TABLE)
