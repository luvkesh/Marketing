"""approval digest

One daily approval digest for one person, brand, day and channel (backlog I.1.3): which
approvals waited, the gateway request that allowed sending it, and how the send ended.
The unique key makes a second digest for the same person and day impossible. Expand only:
a new table, dropped on downgrade.

Revision ID: 0255
Revises: 0290
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0255"
down_revision = "0290"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "approval_digest",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("approval_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("provider_ref", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("channel IN ('email')", name=op.f("ck_approval_digest_channel_valid")),
        sa.CheckConstraint(
            "status IN ('queued', 'sent', 'failed', 'unknown', 'skipped')",
            name=op.f("ck_approval_digest_status_valid"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(approval_ids) = 'array' AND jsonb_array_length(approval_ids) >= 1",
            name=op.f("ck_approval_digest_approval_ids_list"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_approval_digest_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_approval_digest_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_digest")),
        sa.UniqueConstraint(
            "brand_id",
            "user_id",
            "day",
            "channel",
            name=op.f("uq_approval_digest_brand_id_user_id_day_channel"),
        ),
    )
    op.create_index(
        op.f("ix_approval_digest_organization_id"), "approval_digest", ["organization_id"]
    )
    op.create_index(
        "ix_approval_digest_org_created", "approval_digest", ["organization_id", "created_at"]
    )
    enable_tenant_rls("approval_digest")
    grant_purge("approval_digest")
    grant_dml("approval_digest", delete=False)


def downgrade() -> None:
    op.drop_table("approval_digest")
