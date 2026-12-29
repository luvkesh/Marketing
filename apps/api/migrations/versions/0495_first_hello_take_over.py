"""first hello take over

First Hello part 4, step 5d. ``community_reply.holding``: First Hello's holding message in an
Instagram or Messenger chat, which tells the customer a person will answer and so never
answers the message. ``community_chat``: a chat a person took over, where no automatic reply
goes until a person hands it back (one row per chat, kept when handed back). A tenant table
(row security; rows go with their brand or account).

Expand only. The downgrade removes the holding messages' flag and the chats.

Revision ID: 0495
Revises: 0449
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0495"
down_revision = "0449"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "community_reply",
        sa.Column("holding", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_community_reply_holding_by_agent"),
        "community_reply",
        "NOT holding OR requested_by_agent IS NOT NULL",
    )
    op.create_table(
        "community_chat",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("chat_ref", sa.String(length=200), nullable=False),
        sa.Column("taken_over_by", sa.Uuid(), nullable=True),
        sa.Column("taken_over_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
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
            "channel IN ('instagram_dm', 'messenger')",
            name=op.f("ck_community_chat_channel_valid"),
        ),
        sa.CheckConstraint(
            "(taken_over_by IS NULL) = (taken_over_at IS NULL)",
            name=op.f("ck_community_chat_taken_over_whole"),
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"], ["app_user.id"], name=op.f("fk_community_chat_changed_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["taken_over_by"],
            ["app_user.id"],
            name=op.f("fk_community_chat_taken_over_by_app_user"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_community_chat_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_community_chat_organization_id_brand_id_integration_account_id_integration_account"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_community_chat")),
        sa.UniqueConstraint(
            "integration_account_id",
            "channel",
            "chat_ref",
            name=op.f("uq_community_chat_integration_account_id_channel_chat_ref"),
        ),
    )
    op.create_index(
        op.f("ix_community_chat_organization_id"),
        "community_chat",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("community_chat")
    grant_dml("community_chat", delete=False)
    grant_purge("community_chat")


def downgrade() -> None:
    op.drop_table("community_chat")
    op.drop_constraint(
        op.f("ck_community_reply_holding_by_agent"), "community_reply", type_="check"
    )
    op.drop_column("community_reply", "holding")
