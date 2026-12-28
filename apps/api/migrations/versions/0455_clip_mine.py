"""clip mine

``clip_source``: a long video the business uploaded to be cut into short clips (owner
2026-12-28, Clip Mine), with the rights statement a person ticked, what they asked for,
the words heard in it and how finding and cutting went. ``mined_clip``: one moment of it
and its cut clip.

Revision ID: 0455
Revises: 0445
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0455"
down_revision = "0445"
branch_labels = None
depends_on = None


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


def upgrade() -> None:
    op.create_table(
        "clip_source",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("source_storage_key", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("scan_status", sa.String(length=20), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.BigInteger(), nullable=True),
        sa.Column("rights_by", sa.Uuid(), nullable=False),
        sa.Column("rights_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rights_text", sa.String(length=400), nullable=False),
        sa.Column("language", sa.String(length=10), nullable=False),
        sa.Column("heard_language", sa.String(length=10), nullable=True),
        sa.Column("clip_length", sa.String(length=10), nullable=False),
        sa.Column("clip_count", sa.SmallInteger(), nullable=False),
        sa.Column("frame", sa.String(length=10), nullable=False),
        sa.Column("captions", sa.Boolean(), nullable=False),
        sa.Column("transcript_job", sa.String(length=200), nullable=True),
        sa.Column("words", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("picked_by", sa.String(length=10), nullable=True),
        sa.Column("run_count", sa.Integer(), nullable=False),
        sa.Column("cost_nanos", sa.BigInteger(), nullable=False),
        sa.Column("error_kind", sa.String(length=40), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("created_by_type", sa.String(length=10), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_times(),
        sa.CheckConstraint(
            "created_by_type IN ('user', 'agent', 'system')",
            name=op.f("ck_clip_source_actor_valid"),
        ),
        sa.CheckConstraint(
            "clip_count BETWEEN 1 AND 15", name=op.f("ck_clip_source_count_valid")
        ),
        sa.CheckConstraint("cost_nanos >= 0", name=op.f("ck_clip_source_cost_not_negative")),
        sa.CheckConstraint(
            "status <> 'failed' OR error_kind IS NOT NULL",
            name=op.f("ck_clip_source_failed_says_why"),
        ),
        sa.CheckConstraint("frame IN ('fill', 'fit')", name=op.f("ck_clip_source_frame_valid")),
        sa.CheckConstraint(
            "clip_length IN ('short', 'medium', 'long')",
            name=op.f("ck_clip_source_length_valid"),
        ),
        sa.CheckConstraint(
            "picked_by IS NULL OR picked_by IN ('ai', 'rules')",
            name=op.f("ck_clip_source_picker_valid"),
        ),
        sa.CheckConstraint(
            "rights_by IS NOT NULL AND rights_at IS NOT NULL AND rights_text IS NOT NULL",
            name=op.f("ck_clip_source_rights_recorded"),
        ),
        sa.CheckConstraint("run_count >= 0", name=op.f("ck_clip_source_run_count_valid")),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_clip_source_size_valid")),
        sa.CheckConstraint(
            "status IN ('uploading', 'checking', 'listening', 'finding', 'cutting', 'ready', "
            "'failed')",
            name=op.f("ck_clip_source_status_valid"),
        ),
        sa.ForeignKeyConstraint(["rights_by"], ["app_user.id"], name="fk_clip_source_rights_by"),
        _brand("clip_source"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clip_source")),
        sa.UniqueConstraint(
            "organization_id", "brand_id", "id",
            name=op.f("uq_clip_source_organization_id_brand_id_id"),
        ),
        sa.UniqueConstraint(
            "source_storage_key", name=op.f("uq_clip_source_source_storage_key")
        ),
    )  # fmt: skip
    op.create_index("ix_clip_source_brand", "clip_source", ["brand_id", "created_at"])
    op.create_index(op.f("ix_clip_source_organization_id"), "clip_source", ["organization_id"])

    op.create_table(
        "mined_clip",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("start_ms", sa.BigInteger(), nullable=False),
        sa.Column("end_ms", sa.BigInteger(), nullable=False),
        sa.Column("hook", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("why", sa.String(length=400), nullable=False),
        sa.Column("score", sa.SmallInteger(), nullable=False),
        sa.Column("focus", sa.SmallInteger(), nullable=False),
        sa.Column("frame", sa.String(length=10), nullable=True),
        sa.Column("asset_id", sa.Uuid(), nullable=True),
        sa.Column("asset_version_id", sa.Uuid(), nullable=True),
        sa.Column("cut_count", sa.Integer(), nullable=False),
        sa.Column("error_kind", sa.String(length=40), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        *_times(),
        sa.CheckConstraint("cut_count >= 0", name=op.f("ck_mined_clip_cut_count_valid")),
        sa.CheckConstraint(
            "status <> 'failed' OR error_kind IS NOT NULL",
            name=op.f("ck_mined_clip_failed_says_why"),
        ),
        sa.CheckConstraint("focus BETWEEN 0 AND 100", name=op.f("ck_mined_clip_focus_valid")),
        sa.CheckConstraint(
            "(status = 'ready') = (asset_version_id IS NOT NULL)",
            name=op.f("ck_mined_clip_ready_names_version"),
        ),
        sa.CheckConstraint("score BETWEEN 1 AND 100", name=op.f("ck_mined_clip_score_valid")),
        sa.CheckConstraint(
            "status IN ('queued', 'cutting', 'ready', 'failed', 'dropped')",
            name=op.f("ck_mined_clip_status_valid"),
        ),
        sa.CheckConstraint(
            "start_ms >= 0 AND end_ms > start_ms", name=op.f("ck_mined_clip_times_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name="fk_mined_clip_asset",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_version_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
            name="fk_mined_clip_version",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "source_id"],
            ["clip_source.organization_id", "clip_source.brand_id", "clip_source.id"],
            name="fk_mined_clip_source",
            ondelete="CASCADE",
        ),
        _brand("mined_clip"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mined_clip")),
        sa.UniqueConstraint("source_id", "position", name=op.f("uq_mined_clip_source_id_position")),
    )
    op.create_index(op.f("ix_mined_clip_organization_id"), "mined_clip", ["organization_id"])
    for table in ("clip_source", "mined_clip"):
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_mined_clip_organization_id"), table_name="mined_clip")
    op.drop_table("mined_clip")
    op.drop_index(op.f("ix_clip_source_organization_id"), table_name="clip_source")
    op.drop_index("ix_clip_source_brand", table_name="clip_source")
    op.drop_table("clip_source")
