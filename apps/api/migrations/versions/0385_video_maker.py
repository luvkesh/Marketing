"""video maker

``presenter``: a person in the brand's videos (their own model with recorded consent, or a
person the AI made). ``video_project``: a planned short video (backlog 4.2.7) and how
making it went. ``video_cut``: one size of it (Shorts, Reel, 4:5 post, square).

Revision ID: 0385
Revises: 0366
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0385"
down_revision = "0366"
branch_labels = None
depends_on = None

_ACTOR = "created_by_type IN ('user', 'agent', 'system')"


def _times() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
    ]  # fmt: skip


def _brand(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", "brand_id"],
        ["brand.organization_id", "brand.id"],
        name=op.f(f"fk_{table}_organization_id_brand_id_brand"),
        ondelete="CASCADE",
    )


def _version(table: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", "brand_id", column],
        ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
        name=f"fk_{table}_{column.removesuffix('_version_id')}_version",
    )


def upgrade() -> None:
    op.create_table(
        "presenter",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("description", sa.String(length=600), nullable=True),
        sa.Column("photo_version_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("consent_by", sa.Uuid(), nullable=True),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consent_text", sa.String(length=400), nullable=True),
        sa.Column("created_by_type", sa.String(length=10), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        *_times(),
        sa.CheckConstraint(_ACTOR, name=op.f("ck_presenter_actor_valid")),
        sa.CheckConstraint(
            "jsonb_typeof(photo_version_ids) = 'array' "
            "AND jsonb_array_length(photo_version_ids) BETWEEN 1 AND 5",
            name=op.f("ck_presenter_photos_valid"),
        ),
        sa.CheckConstraint(
            "kind <> 'own_photos' OR (consent_by IS NOT NULL AND consent_at IS NOT NULL "
            "AND consent_text IS NOT NULL)",
            name=op.f("ck_presenter_own_photos_have_consent"),
        ),
        sa.CheckConstraint(
            "kind IN ('own_photos', 'ai_made')", name=op.f("ck_presenter_kind_valid")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived')", name=op.f("ck_presenter_status_valid")
        ),
        sa.ForeignKeyConstraint(["consent_by"], ["app_user.id"], name="fk_presenter_consent_by"),
        _brand("presenter"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_presenter")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_presenter_organization_id_brand_id_id"),
        ),
    )
    op.create_index("ix_presenter_brand", "presenter", ["brand_id", "status"])
    op.create_index(op.f("ix_presenter_organization_id"), "presenter", ["organization_id"])

    op.create_table(
        "video_project",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("target_seconds", sa.SmallInteger(), nullable=False),
        sa.Column("formats", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("storyboard", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("presenter_id", sa.Uuid(), nullable=True),
        sa.Column("product_version_id", sa.Uuid(), nullable=True),
        sa.Column("music_version_id", sa.Uuid(), nullable=True),
        sa.Column("shots", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("make_count", sa.Integer(), nullable=False),
        sa.Column("max_cost_nanos", sa.BigInteger(), nullable=True),
        sa.Column("cost_nanos", sa.BigInteger(), nullable=False),
        sa.Column("error_kind", sa.String(length=40), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("created_by_type", sa.String(length=10), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("made_at", sa.DateTime(timezone=True), nullable=True),
        *_times(),
        sa.CheckConstraint(_ACTOR, name=op.f("ck_video_project_actor_valid")),
        sa.CheckConstraint(
            "jsonb_typeof(formats) = 'array' AND jsonb_array_length(formats) BETWEEN 1 AND 4",
            name=op.f("ck_video_project_formats_valid"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR error_kind IS NOT NULL",
            name=op.f("ck_video_project_failed_says_why"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'making', 'cutting', 'ready', 'failed')",
            name=op.f("ck_video_project_status_valid"),
        ),
        sa.CheckConstraint("cost_nanos >= 0", name=op.f("ck_video_project_cost_not_negative")),
        sa.CheckConstraint("make_count >= 0", name=op.f("ck_video_project_make_count_valid")),
        sa.CheckConstraint(
            "target_seconds BETWEEN 6 AND 60", name=op.f("ck_video_project_length_valid")
        ),
        _version("video_project", "music_version_id"),
        _version("video_project", "product_version_id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "presenter_id"],
            ["presenter.organization_id", "presenter.brand_id", "presenter.id"],
            name="fk_video_project_presenter",
        ),
        _brand("video_project"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_project")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_video_project_organization_id_brand_id_id"),
        ),
    )
    op.create_index("ix_video_project_brand", "video_project", ["brand_id", "created_at"])
    op.create_index(op.f("ix_video_project_organization_id"), "video_project", ["organization_id"])

    op.create_table(
        "video_cut",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("format", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("asset_version_id", sa.Uuid(), nullable=True),
        sa.Column("error_kind", sa.String(length=40), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_times(),
        sa.CheckConstraint(
            "(status = 'ready') = (asset_version_id IS NOT NULL)",
            name=op.f("ck_video_cut_ready_names_version"),
        ),
        sa.CheckConstraint(
            "format IN ('shorts', 'reel', 'post', 'square')", name=op.f("ck_video_cut_format_valid")
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR error_kind IS NOT NULL",
            name=op.f("ck_video_cut_failed_says_why"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'cutting', 'ready', 'failed')",
            name=op.f("ck_video_cut_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name="fk_video_cut_asset",
        ),
        _version("video_cut", "asset_version_id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "project_id"],
            ["video_project.organization_id", "video_project.brand_id", "video_project.id"],
            name="fk_video_cut_project",
            ondelete="CASCADE",
        ),
        _brand("video_cut"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_video_cut")),
        sa.UniqueConstraint("project_id", "format", name=op.f("uq_video_cut_project_id_format")),
    )
    op.create_index(op.f("ix_video_cut_organization_id"), "video_cut", ["organization_id"])
    for table in ("presenter", "video_project", "video_cut"):
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_video_cut_organization_id"), table_name="video_cut")
    op.drop_table("video_cut")
    op.drop_index(op.f("ix_video_project_organization_id"), table_name="video_project")
    op.drop_index("ix_video_project_brand", table_name="video_project")
    op.drop_table("video_project")
    op.drop_index(op.f("ix_presenter_organization_id"), table_name="presenter")
    op.drop_index("ix_presenter_brand", table_name="presenter")
    op.drop_table("presenter")
