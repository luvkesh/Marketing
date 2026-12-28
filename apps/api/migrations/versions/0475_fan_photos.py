"""fan photos

``fan_photo``: a customer's own post about the brand (its link, who posted it, its state)
and, once the owner said yes, the photo in Files. ``fan_photo_event``: the record of every
step (asked, said yes, said no, changed their mind) with the ask as sent and the owner's
own words. Append-only: the app may only insert, so the record is never changed.

Revision ID: 0475
Revises: 0485
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0475"
down_revision = "0485"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fan_photo",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=15), nullable=False),
        sa.Column("post_url", sa.String(length=1000), nullable=False),
        sa.Column("post_ref", sa.String(length=200), nullable=True),
        sa.Column("author_handle", sa.String(length=100), nullable=False),
        sa.Column("caption", sa.String(length=2200), nullable=True),
        sa.Column("media_url", sa.String(length=1000), nullable=True),
        sa.Column("found_by", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("agree_tag", sa.String(length=40), nullable=False),
        sa.Column("scope", sa.String(length=15), nullable=False),
        sa.Column("request", sa.String(length=2000), nullable=True),
        sa.Column("asset_id", sa.Uuid(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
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
            "asset_id IS NULL OR status IN ('agreed', 'withdrawn')",
            name=op.f("ck_fan_photo_kept_after_yes"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_fan_photo_realm_valid")
        ),
        sa.CheckConstraint(
            "found_by IN ('person', 'instagram_tag', 'instagram_mention')",
            name=op.f("ck_fan_photo_found_by_valid"),
        ),
        sa.CheckConstraint(
            "media_url IS NULL OR media_url LIKE 'https://%'", name=op.f("ck_fan_photo_media_https")
        ),
        sa.CheckConstraint(
            "platform IN ('instagram', 'facebook', 'tiktok', 'youtube', 'x', 'threads', 'other')",
            name=op.f("ck_fan_photo_platform_valid"),
        ),
        sa.CheckConstraint("post_url LIKE 'https://%'", name=op.f("ck_fan_photo_post_https")),
        sa.CheckConstraint(
            "scope IN ('posts', 'posts_and_ads')", name=op.f("ck_fan_photo_scope_valid")
        ),
        sa.CheckConstraint(
            "status IN ('found', 'asked', 'agreed', 'declined', 'withdrawn', 'dismissed')",
            name=op.f("ck_fan_photo_status_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('found', 'dismissed') OR request IS NOT NULL",
            name=op.f("ck_fan_photo_answer_after_ask"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_fan_photo_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name=op.f("fk_fan_photo_organization_id_brand_id_asset_id_creative_asset"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_fan_photo_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fan_photo")),
        sa.UniqueConstraint("asset_id", name=op.f("uq_fan_photo_asset_id")),
        sa.UniqueConstraint("brand_id", "post_url", name=op.f("uq_fan_photo_brand_id_post_url")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_fan_photo_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_fan_photo_brand_status", "fan_photo", ["brand_id", "status", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_fan_photo_organization_id"), "fan_photo", ["organization_id"], unique=False
    )
    op.create_table(
        "fan_photo_event",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("fan_photo_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("words", sa.String(length=2000), nullable=True),
        sa.Column("via", sa.String(length=10), nullable=True),
        sa.Column("proof_url", sa.String(length=1000), nullable=True),
        sa.Column("asset_id", sa.Uuid(), nullable=True),
        sa.Column("by_user", sa.Uuid(), nullable=True),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "kind <> 'agreed' OR (words IS NOT NULL AND via IS NOT NULL)",
            name=op.f("ck_fan_photo_event_yes_has_words"),
        ),
        sa.CheckConstraint(
            "kind <> 'asked' OR words IS NOT NULL", name=op.f("ck_fan_photo_event_ask_has_words")
        ),
        sa.CheckConstraint(
            "kind IN ('added', 'asked', 'agreed', 'declined', 'withdrawn', 'dismissed', 'reopened', 'photo_kept')",
            name=op.f("ck_fan_photo_event_kind_valid"),
        ),
        sa.CheckConstraint(
            "proof_url IS NULL OR proof_url LIKE 'https://%'",
            name=op.f("ck_fan_photo_event_proof_https"),
        ),
        sa.CheckConstraint(
            "via IS NULL OR via IN ('comment', 'message', 'email', 'in_person', 'other')",
            name=op.f("ck_fan_photo_event_via_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["by_user"], ["app_user.id"], name=op.f("fk_fan_photo_event_by_user_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "fan_photo_id"],
            ["fan_photo.organization_id", "fan_photo.brand_id", "fan_photo.id"],
            name=op.f("fk_fan_photo_event_organization_id_brand_id_fan_photo_id_fan_photo"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fan_photo_event")),
    )
    op.create_index(
        op.f("ix_fan_photo_event_organization_id"),
        "fan_photo_event",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_fan_photo_event_photo", "fan_photo_event", ["fan_photo_id", "at"], unique=False
    )
    for table in ("fan_photo", "fan_photo_event"):
        enable_tenant_rls(table)
        grant_purge(table)
    grant_dml("fan_photo", delete=False)
    grant_dml("fan_photo_event", append_only=True)


def downgrade() -> None:
    op.drop_table("fan_photo_event")
    op.drop_table("fan_photo")
