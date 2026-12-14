"""community replies

``community_reply`` (backlog 5.6.2): the brand's reply to a comment, sent as
``community.reply`` through the Action Gateway as the person who asked for it, with its
attempts and the platform's id and link once its own read verified the reply. Never deleted
by the app.

Revision ID: 0064
Revises: 0063
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "community_reply",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("comment_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("text", sa.String(length=10000), nullable=False),
        sa.Column("on_escalated", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("external_id", sa.String(length=200), nullable=True),
        sa.Column("url", sa.String(length=1000), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_community_reply_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'sent' OR (external_id IS NOT NULL AND verified_at IS NOT NULL)",
            name=op.f("ck_community_reply_sent_is_verified"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'awaiting_approval', 'sending', 'sent', 'unknown', 'failed')",
            name=op.f("ck_community_reply_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL",
            name=op.f("ck_community_reply_says_why"),
        ),
        sa.CheckConstraint(
            "attempts BETWEEN 0 AND 5", name=op.f("ck_community_reply_attempts_range")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_community_reply_organization_id_action_request_id_action_request"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "comment_id"],
            [
                "community_comment.organization_id",
                "community_comment.brand_id",
                "community_comment.id",
            ],
            name=op.f("fk_community_reply_organization_id_brand_id_comment_id_community_comment"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_community_reply_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_community_reply_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_community_reply_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_community_reply")),
        sa.UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name=op.f("uq_community_reply_organization_id_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_community_reply_comment", "community_reply", ["comment_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_community_reply_organization_id"),
        "community_reply",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("community_reply")
    grant_purge("community_reply")
    grant_dml("community_reply", delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_community_reply_organization_id"), table_name="community_reply")
    op.drop_index("ix_community_reply_comment", table_name="community_reply")
    op.drop_table("community_reply")
