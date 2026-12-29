"""inbox reads

First Hello part 4, step 3: whether an account's comments or private messages could be
read, and why not (``inbox_read``, one row per account and resource, replaced by each read),
for Inbox's "can't read, and why". A tenant table (row security; rows go with their account
or organization). Expand only.

Revision ID: 0448
Revises: 0447
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0448"
down_revision = "0447"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inbox_read",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("resource", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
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
            "resource IN ('post_comments', 'messages')",
            name=op.f("ck_inbox_read_resource_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('reading', 'cant_read')", name=op.f("ck_inbox_read_status_valid")
        ),
        sa.CheckConstraint(
            "status = 'reading' OR reason IS NOT NULL",
            name=op.f("ck_inbox_read_cant_read_has_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_inbox_read_organization_id_brand_id_integration_account_id_integration_account"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_inbox_read_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inbox_read")),
        sa.UniqueConstraint(
            "organization_id",
            "integration_account_id",
            "resource",
            name=op.f("uq_inbox_read_organization_id_integration_account_id_resource"),
        ),
    )
    op.create_index(
        op.f("ix_inbox_read_organization_id"), "inbox_read", ["organization_id"], unique=False
    )
    enable_tenant_rls("inbox_read")
    grant_dml("inbox_read", delete=False)
    grant_purge("inbox_read")


def downgrade() -> None:
    op.drop_table("inbox_read")
