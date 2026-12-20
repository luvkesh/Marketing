"""The approval digest on WhatsApp: the channel and a person's own number

Backlog I.1.4. ``approval_digest.channel`` may be ``whatsapp``, and ``notice_phone`` keeps
the WhatsApp number a member of the team gave for their own notices, with when they agreed.

Revision ID: 0257
Revises: 0256
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0257"
down_revision = "0256"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_approval_digest_channel_valid"), "approval_digest", type_="check")
    op.create_check_constraint(
        op.f("ck_approval_digest_channel_valid"),
        "approval_digest",
        "channel IN ('email', 'whatsapp')",
    )
    op.create_table(
        "notice_phone",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("phone", sa.String(length=16), nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "phone ~ '^\\+[1-9][0-9]{7,14}$'", name=op.f("ck_notice_phone_phone_e164")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name=op.f("fk_notice_phone_organization_id_organization"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_notice_phone_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notice_phone")),
        sa.UniqueConstraint(
            "organization_id", "user_id", name=op.f("uq_notice_phone_organization_id_user_id")
        ),
    )
    op.create_index(op.f("ix_notice_phone_organization_id"), "notice_phone", ["organization_id"])
    enable_tenant_rls("notice_phone")
    grant_purge("notice_phone")
    grant_dml("notice_phone", delete=True)


def downgrade() -> None:
    op.drop_table("notice_phone")
    op.drop_constraint(op.f("ck_approval_digest_channel_valid"), "approval_digest", type_="check")
    # Digests already sent on WhatsApp are kept: the old rule is put back for new rows only.
    op.execute(
        "ALTER TABLE approval_digest ADD CONSTRAINT ck_approval_digest_channel_valid CHECK "
        "(channel IN ('email')) NOT VALID"
    )
