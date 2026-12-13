"""policy set

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "policy_set",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("rules", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("version >= 1", name=op.f("ck_policy_set_version_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_set")),
        sa.UniqueConstraint(
            "organization_id", "version", name=op.f("uq_policy_set_organization_id_version")
        ),
    )
    op.create_index(
        "ix_policy_set_current",
        "policy_set",
        ["organization_id"],
        unique=True,
        postgresql_where="superseded_at IS NULL",
    )
    op.create_index(
        op.f("ix_policy_set_organization_id"), "policy_set", ["organization_id"], unique=False
    )
    enable_tenant_rls("policy_set")
    # A version is never rewritten or deleted; superseding it is the only change.
    op.execute("GRANT SELECT, INSERT ON policy_set TO mos_app")
    op.execute("GRANT UPDATE (superseded_at) ON policy_set TO mos_app")
    # Expand: a new column with a default, so existing rows and older code keep working.
    op.add_column(
        "action_request",
        sa.Column(
            "policy_dry_run",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("action_request", "policy_dry_run")
    op.drop_index(op.f("ix_policy_set_organization_id"), table_name="policy_set")
    op.drop_index(
        "ix_policy_set_current", table_name="policy_set", postgresql_where="superseded_at IS NULL"
    )
    op.drop_table("policy_set")
