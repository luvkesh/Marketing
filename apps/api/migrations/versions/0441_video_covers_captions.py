"""Starring You part 2 (ADR-045): a cover picture and captions for each cut, the TikTok
and LinkedIn sizes, and the day a video is planned for.

``video_cut`` gains ``cover_asset_id`` and ``cover_version_id`` (the cover is its own image
asset, checked like any file) and ``captions`` (the spoken lines' caption cues). The size
checks widen: ``video_cut.format`` takes ``tiktok`` and ``linkedin``, and a project may ask
for up to six sizes. ``video_project.planned_for``: the day a video of a week planned from
scripts is meant to go out. Expand only; the downgrade needs no cut of the new sizes and no
project with more than four.

Revision ID: 0441
Revises: 0446
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0441"
down_revision = "0446"
branch_labels = None
depends_on = None

OLD_FORMATS = "format IN ('shorts', 'reel', 'post', 'square')"
NEW_FORMATS = "format IN ('shorts', 'reel', 'tiktok', 'post', 'linkedin', 'square')"
OLD_SIZES = "jsonb_typeof(formats) = 'array' AND jsonb_array_length(formats) BETWEEN 1 AND 4"
NEW_SIZES = "jsonb_typeof(formats) = 'array' AND jsonb_array_length(formats) BETWEEN 1 AND 6"


def upgrade() -> None:
    op.add_column("video_project", sa.Column("planned_for", sa.Date(), nullable=True))
    op.add_column("video_cut", sa.Column("cover_asset_id", sa.Uuid(), nullable=True))
    op.add_column("video_cut", sa.Column("cover_version_id", sa.Uuid(), nullable=True))
    op.add_column(
        "video_cut",
        sa.Column("captions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_foreign_key(
        "fk_video_cut_cover_asset",
        "video_cut",
        "creative_asset",
        ["organization_id", "brand_id", "cover_asset_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_foreign_key(
        "fk_video_cut_cover_version",
        "video_cut",
        "asset_version",
        ["organization_id", "brand_id", "cover_version_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_check_constraint(
        op.f("ck_video_cut_captions_valid"),
        "video_cut",
        "captions IS NULL OR jsonb_typeof(captions) = 'array'",
    )
    op.drop_constraint(op.f("ck_video_cut_format_valid"), "video_cut", type_="check")
    op.create_check_constraint(op.f("ck_video_cut_format_valid"), "video_cut", NEW_FORMATS)
    op.drop_constraint(op.f("ck_video_project_formats_valid"), "video_project", type_="check")
    op.create_check_constraint(op.f("ck_video_project_formats_valid"), "video_project", NEW_SIZES)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_video_project_formats_valid"), "video_project", type_="check")
    op.create_check_constraint(op.f("ck_video_project_formats_valid"), "video_project", OLD_SIZES)
    op.drop_constraint(op.f("ck_video_cut_format_valid"), "video_cut", type_="check")
    op.create_check_constraint(op.f("ck_video_cut_format_valid"), "video_cut", OLD_FORMATS)
    op.drop_constraint(op.f("ck_video_cut_captions_valid"), "video_cut", type_="check")
    op.drop_constraint("fk_video_cut_cover_version", "video_cut", type_="foreignkey")
    op.drop_constraint("fk_video_cut_cover_asset", "video_cut", type_="foreignkey")
    for column in ("captions", "cover_version_id", "cover_asset_id"):
        op.drop_column("video_cut", column)
    op.drop_column("video_project", "planned_for")
