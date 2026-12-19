"""draft notes

``draft_note``: a reviewer's comment on a draft of master content or of a channel
adaptation, or a suggested change to a passage of it, kept until a newer version carries
it, the writer answers or a person sets it aside.

Revision ID: 0260
Revises: 0150
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0260"
down_revision = "0150"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "draft_note",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("subject_type", sa.String(length=20), nullable=False),
        sa.Column("brief_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=True),
        sa.Column("format", sa.String(length=30), nullable=True),
        sa.Column("made_on_id", sa.Uuid(), nullable=False),
        sa.Column("made_on_version", sa.Integer(), nullable=False),
        sa.Column("field", sa.String(length=60), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("replacement", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("author_user_id", sa.Uuid(), nullable=False),
        sa.Column("reply", sa.Text(), nullable=True),
        sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replied_by_type", sa.String(length=10), nullable=True),
        sa.Column("replied_by_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by_type", sa.String(length=10), nullable=True),
        sa.Column("resolved_by_id", sa.Uuid(), nullable=True),
        sa.Column("applied_in_id", sa.Uuid(), nullable=True),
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
            "(kind = 'suggestion') = (replacement IS NOT NULL) AND (kind <> 'suggestion' OR quote IS NOT NULL) AND (kind <> 'comment' OR body IS NOT NULL)",
            name=op.f("ck_draft_note_says_what_it_asks"),
        ),
        sa.CheckConstraint(
            "(status = 'applied') = (applied_in_id IS NOT NULL) AND (status <> 'applied' OR kind = 'suggestion')",
            name=op.f("ck_draft_note_applied_names_its_version"),
        ),
        sa.CheckConstraint(
            "(status IN ('applied', 'dismissed')) = (resolved_at IS NOT NULL) AND (resolved_at IS NULL) = (resolved_by_type IS NULL)",
            name=op.f("ck_draft_note_resolved_has_time"),
        ),
        sa.CheckConstraint(
            "(subject_type = 'channel_adaptation') = (channel IS NOT NULL) AND (channel IS NULL) = (format IS NULL)",
            name=op.f("ck_draft_note_adaptation_names_its_format"),
        ),
        sa.CheckConstraint(
            "kind IN ('comment', 'suggestion')", name=op.f("ck_draft_note_kind_valid")
        ),
        sa.CheckConstraint(
            "replied_by_type IS NULL OR replied_by_type IN ('user', 'agent', 'system')",
            name=op.f("ck_draft_note_replier_valid"),
        ),
        sa.CheckConstraint(
            "resolved_by_type IS NULL OR resolved_by_type IN ('user', 'agent', 'system')",
            name=op.f("ck_draft_note_resolver_valid"),
        ),
        sa.CheckConstraint(
            "status <> 'answered' OR reply IS NOT NULL",
            name=op.f("ck_draft_note_answered_has_reply"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'applied', 'answered', 'dismissed')",
            name=op.f("ck_draft_note_status_valid"),
        ),
        sa.CheckConstraint(
            "subject_type IN ('master_content', 'channel_adaptation')",
            name=op.f("ck_draft_note_subject_valid"),
        ),
        sa.CheckConstraint(
            "(reply IS NULL) = (replied_at IS NULL) AND (reply IS NULL) = (replied_by_type IS NULL)",
            name=op.f("ck_draft_note_reply_names_its_writer"),
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"], ["app_user.id"], name=op.f("fk_draft_note_author_user_id_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
            name=op.f("fk_draft_note_organization_id_brand_id_brief_id_content_brief"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_draft_note_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_draft_note")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_draft_note_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_draft_note_line",
        "draft_note",
        ["brief_id", "subject_type", "channel", "format", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_draft_note_organization_id"), "draft_note", ["organization_id"], unique=False
    )
    enable_tenant_rls("draft_note")
    grant_purge("draft_note")
    grant_dml("draft_note", delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_draft_note_organization_id"), table_name="draft_note")
    op.drop_index("ix_draft_note_line", table_name="draft_note")
    op.drop_table("draft_note")
