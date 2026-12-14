"""approval

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "approval",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=False),
        sa.Column("required_permission", sa.String(length=60), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("comment", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(status = 'pending') = (decided_at IS NULL)",
            name=op.f("ck_approval_decided_when_final"),
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_by IS NOT NULL)",
            name=op.f("ck_approval_person_decides"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'void')",
            name=op.f("ck_approval_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('rejected', 'void') OR comment IS NOT NULL",
            name=op.f("ck_approval_reason_given"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_approval_organization_id_action_request_id_action_request"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_approval_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval")),
        sa.UniqueConstraint("action_request_id", name=op.f("uq_approval_action_request_id")),
    )
    op.create_index(
        op.f("ix_approval_organization_id"), "approval", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_approval_pending",
        "approval",
        ["organization_id", "brand_id", "expires_at"],
        unique=False,
        postgresql_where="status = 'pending'",
    )
    enable_tenant_rls("approval")
    # Only the decision columns can change: the request, payload hash, required permission
    # and expiry an approval is bound to cannot be rewritten. Rows are never deleted.
    op.execute("GRANT SELECT, INSERT ON approval TO mos_app")
    op.execute("GRANT UPDATE (status, decided_by, decided_at, comment) ON approval TO mos_app")


def downgrade() -> None:
    op.drop_index(
        "ix_approval_pending", table_name="approval", postgresql_where="status = 'pending'"
    )
    op.drop_index(op.f("ix_approval_organization_id"), table_name="approval")
    op.drop_table("approval")
