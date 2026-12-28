"""Starring You (ADR-045): a person in the brand's videos can be the member themselves, with
their own cloned voice, and can be erased.

``presenter`` gains ``person_user_id`` (the member who is this person: only they may clone
their voice), the voice (``voice_provider``, ``voice_ref``: the provider's id of the clone,
``voice_sample_version_id``: the recording it was cloned from, which starts with the
consent the person read aloud, ``voice_consent_at``, ``voice_consent_text``) and
``erased_at``. Status ``erased``: the photos, the recording and the clone are deleted and
only the row stays, so videos made before still say who was in them. Expand only: the old
checks are replaced by wider ones; the downgrade drops the columns and needs no erased row.

Revision ID: 0440
Revises: 0451
"""

import sqlalchemy as sa
from alembic import op

revision = "0440"
down_revision = "0451"
branch_labels = None
depends_on = None

OLD_PHOTOS = (
    "jsonb_typeof(photo_version_ids) = 'array' "
    "AND jsonb_array_length(photo_version_ids) BETWEEN 1 AND 5"
)
NEW_PHOTOS = (
    "jsonb_typeof(photo_version_ids) = 'array' AND (status = 'erased' "
    "OR jsonb_array_length(photo_version_ids) BETWEEN 1 AND 5)"
)
VOICE = (
    "voice_ref IS NULL OR (voice_provider IS NOT NULL AND person_user_id IS NOT NULL "
    "AND voice_sample_version_id IS NOT NULL AND voice_consent_at IS NOT NULL "
    "AND voice_consent_text IS NOT NULL)"
)
ERASED = (
    "status <> 'erased' OR (erased_at IS NOT NULL AND voice_ref IS NULL "
    "AND voice_sample_version_id IS NULL AND jsonb_array_length(photo_version_ids) = 0)"
)


def upgrade() -> None:
    op.add_column("presenter", sa.Column("person_user_id", sa.Uuid(), nullable=True))
    op.add_column("presenter", sa.Column("voice_provider", sa.String(length=20), nullable=True))
    op.add_column("presenter", sa.Column("voice_ref", sa.String(length=100), nullable=True))
    op.add_column("presenter", sa.Column("voice_sample_version_id", sa.Uuid(), nullable=True))
    op.add_column(
        "presenter", sa.Column("voice_consent_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "presenter", sa.Column("voice_consent_text", sa.String(length=600), nullable=True)
    )
    op.add_column("presenter", sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_presenter_person_user", "presenter", "app_user", ["person_user_id"], ["id"]
    )
    op.create_foreign_key(
        "fk_presenter_voice_sample_version",
        "presenter",
        "asset_version",
        ["organization_id", "brand_id", "voice_sample_version_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.drop_constraint(op.f("ck_presenter_status_valid"), "presenter", type_="check")
    op.create_check_constraint(
        op.f("ck_presenter_status_valid"), "presenter", "status IN ('active', 'archived', 'erased')"
    )
    op.drop_constraint(op.f("ck_presenter_photos_valid"), "presenter", type_="check")
    op.create_check_constraint(op.f("ck_presenter_photos_valid"), "presenter", NEW_PHOTOS)
    op.create_check_constraint(op.f("ck_presenter_voice_valid"), "presenter", VOICE)
    op.create_check_constraint(op.f("ck_presenter_erased_valid"), "presenter", ERASED)
    # One own twin per member and brand (erased ones do not count).
    op.create_index(
        "uq_presenter_person",
        "presenter",
        ["brand_id", "person_user_id"],
        unique=True,
        postgresql_where=sa.text("person_user_id IS NOT NULL AND status <> 'erased'"),
    )


def downgrade() -> None:
    op.drop_index("uq_presenter_person", table_name="presenter")
    op.drop_constraint(op.f("ck_presenter_erased_valid"), "presenter", type_="check")
    op.drop_constraint(op.f("ck_presenter_voice_valid"), "presenter", type_="check")
    op.drop_constraint(op.f("ck_presenter_photos_valid"), "presenter", type_="check")
    op.create_check_constraint(op.f("ck_presenter_photos_valid"), "presenter", OLD_PHOTOS)
    op.drop_constraint(op.f("ck_presenter_status_valid"), "presenter", type_="check")
    op.create_check_constraint(
        op.f("ck_presenter_status_valid"), "presenter", "status IN ('active', 'archived')"
    )
    op.drop_constraint("fk_presenter_voice_sample_version", "presenter", type_="foreignkey")
    op.drop_constraint("fk_presenter_person_user", "presenter", type_="foreignkey")
    for column in (
        "erased_at",
        "voice_consent_text",
        "voice_consent_at",
        "voice_sample_version_id",
        "voice_ref",
        "voice_provider",
        "person_user_id",
    ):
        op.drop_column("presenter", column)
