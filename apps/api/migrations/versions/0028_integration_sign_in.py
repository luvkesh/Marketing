"""integration sign in

A person"s sign-in with a platform (backlog 2.5.3), from the redirect to choosing which
accounts to connect. Kept, not deleted, so each sign-in can be traced.

Revision ID: 0028
Revises: 0027
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "integration_sign_in",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("started_by", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("code_verifier", sa.String(length=128), nullable=True),
        sa.Column("scopes", postgresql.ARRAY(sa.String(length=300)), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("signed_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("credential_id", sa.Uuid(), nullable=True),
        sa.Column("accounts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=True),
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
            "(status = 'started') = (code_verifier IS NOT NULL)",
            name=op.f("ck_integration_sign_in_verifier_only_while_started"),
        ),
        sa.CheckConstraint(
            "status IN ('started', 'signed_in', 'failed', 'expired')",
            name=op.f("ck_integration_sign_in_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_integration_sign_in_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "credential_id"],
            ["integration_credential.organization_id", "integration_credential.id"],
            name="fk_integration_sign_in_credential",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_sign_in")),
    )
    op.create_index(
        op.f("ix_integration_sign_in_organization_id"),
        "integration_sign_in",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("integration_sign_in")
    # Sign-ins end as expired or failed; they are never deleted.
    grant_dml("integration_sign_in", delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_integration_sign_in_organization_id"), table_name="integration_sign_in")
    op.drop_table("integration_sign_in")
