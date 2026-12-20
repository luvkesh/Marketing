"""posts made again from a post that worked

``post_reuse``: the calendar entry and draft brief made from a post that went out, with
the post they came from, what could not come along, who asked and when. Append-only.

Revision ID: 0270
Revises: 0305
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0270"
down_revision = "0305"
branch_labels = None
depends_on = None

TABLE = "post_reuse"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column("calendar_entry_id", sa.Uuid(), nullable=False),
        sa.Column("brief_id", sa.Uuid(), nullable=False),
        sa.Column("left_out", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "jsonb_typeof(left_out) = 'array'", name=op.f("ck_post_reuse_left_out_listed")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_post_reuse_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
            name=op.f("fk_post_reuse_publication"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
            name=op.f("fk_post_reuse_calendar_entry"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
            name=op.f("fk_post_reuse_brief"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_post_reuse_created_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_post_reuse")),
        sa.UniqueConstraint("calendar_entry_id", name=op.f("uq_post_reuse_calendar_entry_id")),
    )
    op.create_index(op.f("ix_post_reuse_organization_id"), TABLE, ["organization_id"])
    op.create_index("ix_post_reuse_publication", TABLE, ["publication_id"])
    enable_tenant_rls(TABLE)
    grant_dml(TABLE, append_only=True)
    grant_purge(TABLE)


def downgrade() -> None:
    op.drop_table(TABLE)
