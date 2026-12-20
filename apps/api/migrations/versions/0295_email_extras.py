"""email extras: a set send time, a second subject line, test sends

``email_campaign.send_at``: when the first batch may go, when the person chose a time.
``email_campaign.subject_b`` and ``content_hash_b``: a second subject line to test; each
recipient's ``email_message.variant`` says which one it carries. ``email_test_send``: a
copy of a campaign's email sent to the person who asked (``email.test_send``).

Revision ID: 0295
Revises: 0260
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0295"
down_revision = "0260"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("email_campaign", sa.Column("send_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("email_campaign", sa.Column("subject_b", sa.String(length=998), nullable=True))
    op.add_column(
        "email_campaign", sa.Column("content_hash_b", sa.String(length=64), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_email_campaign_scheduled_is_asked"),
        "email_campaign",
        "send_at IS NULL OR requested_at IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_email_campaign_second_subject_hashed"),
        "email_campaign",
        "(subject_b IS NULL) = (content_hash_b IS NULL)",
    )
    op.add_column("email_message", sa.Column("variant", sa.String(length=1), nullable=True))
    op.create_check_constraint(
        op.f("ck_email_message_variant_valid"),
        "email_message",
        "variant IS NULL OR variant IN ('a', 'b')",
    )

    op.create_table(
        "email_test_send",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column("variant", sa.String(length=1), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("provider_ref", sa.String(length=200), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('queued', 'awaiting_approval', 'sending', 'sent', 'failed', 'unknown')",
            name=op.f("ck_email_test_send_status_valid"),
        ),
        sa.CheckConstraint("variant IN ('a', 'b')", name=op.f("ck_email_test_send_variant_valid")),
        sa.CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL",
            name=op.f("ck_email_test_send_says_why"),
        ),
        sa.CheckConstraint(
            "(status IN ('queued', 'awaiting_approval', 'sending')) = (finished_at IS NULL)",
            name=op.f("ck_email_test_send_settled_has_time"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_email_test_send_organization_id_action_request_id_action_request"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["email_campaign.organization_id", "email_campaign.brand_id", "email_campaign.id"],
            name=op.f("fk_email_test_send_organization_id_brand_id_campaign_id_email_campaign"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_email_test_send_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_test_send")),
        sa.UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name=op.f("uq_email_test_send_organization_id_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_email_test_send_campaign",
        "email_test_send",
        ["campaign_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_email_test_send_organization_id"),
        "email_test_send",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("email_test_send")
    grant_purge("email_test_send")
    grant_dml("email_test_send", delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_email_test_send_organization_id"), table_name="email_test_send")
    op.drop_index("ix_email_test_send_campaign", table_name="email_test_send")
    op.drop_table("email_test_send")
    op.drop_constraint(op.f("ck_email_message_variant_valid"), "email_message", type_="check")
    op.drop_column("email_message", "variant")
    op.drop_constraint(
        op.f("ck_email_campaign_second_subject_hashed"), "email_campaign", type_="check"
    )
    op.drop_constraint(
        op.f("ck_email_campaign_scheduled_is_asked"), "email_campaign", type_="check"
    )
    op.drop_column("email_campaign", "content_hash_b")
    op.drop_column("email_campaign", "subject_b")
    op.drop_column("email_campaign", "send_at")
