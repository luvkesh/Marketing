"""list and count indexes

Indexes only (speed hunt, round 3), so a busy brand's lists and counts stop reading every
row:

- ``contact (organization_id, brand_id, data_realm)``: the contacts summary counts each realm
  apart; the sample (demo) count walked every live contact.
- ``contact (organization_id, brand_id, created_at DESC, id DESC)``: the contacts list and the
  CSV export, newest first.
- ``consent_event`` newest event per contact, channel and purpose, now with ``id`` last (the
  tie-break the reads order by) and the status kept in the index. It replaces
  ``ix_consent_event_current``, which is its prefix.
- ``community_comment (organization_id, brand_id, status, commented_at DESC, id DESC)``: the
  comments list, newest first within each status.

Revision ID: 0415
Revises: 0410
"""

import sqlalchemy as sa
from alembic import op

revision = "0415"
down_revision = "0410"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_contact_realm", "contact", ["organization_id", "brand_id", "data_realm"])
    op.create_index(
        "ix_contact_newest",
        "contact",
        ["organization_id", "brand_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_consent_event_latest",
        "consent_event",
        [
            "contact_id",
            "channel",
            "purpose",
            sa.text("occurred_at DESC"),
            sa.text("recorded_at DESC"),
            sa.text("id DESC"),
        ],
        postgresql_include=["status"],
    )
    op.drop_index("ix_consent_event_current", table_name="consent_event")
    op.create_index(
        "ix_community_comment_status_time",
        "community_comment",
        [
            "organization_id",
            "brand_id",
            "status",
            sa.text("commented_at DESC"),
            sa.text("id DESC"),
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_community_comment_status_time", table_name="community_comment")
    op.create_index(
        "ix_consent_event_current",
        "consent_event",
        [
            "contact_id",
            "channel",
            "purpose",
            sa.text("occurred_at DESC"),
            sa.text("recorded_at DESC"),
        ],
    )
    op.drop_index("ix_consent_event_latest", table_name="consent_event")
    op.drop_index("ix_contact_newest", table_name="contact")
    op.drop_index("ix_contact_realm", table_name="contact")
