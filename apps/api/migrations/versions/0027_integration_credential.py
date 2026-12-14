"""integration credential

The credential vault (backlog 2.4.5, ADR-021): each platform sign-in, sealed with its own
KMS data key. Integration accounts point at the sign-in they read with; a sign-in is
replaced on refresh and deleted once no account uses it.

Revision ID: 0027
Revises: 0026
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "integration_credential",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("key_provider", sa.String(length=20), nullable=False),
        sa.Column("key_id", sa.String(length=300), nullable=False),
        sa.Column("wrapped_key", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.String(length=300)), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("has_refresh_token", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("stored_by", sa.Uuid(), nullable=True),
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
            "key_provider IN ('aws_kms', 'local')",
            name=op.f("ck_integration_credential_key_provider_valid"),
        ),
        sa.CheckConstraint("kind IN ('oauth2')", name=op.f("ck_integration_credential_kind_valid")),
        sa.CheckConstraint(
            "octet_length(nonce) = 12", name=op.f("ck_integration_credential_nonce_length")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_integration_credential_version_positive")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_integration_credential_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_credential")),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_integration_credential_organization_id_id")
        ),
    )
    op.create_index(
        op.f("ix_integration_credential_organization_id"),
        "integration_credential",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("integration_credential")
    # Replaced on refresh; deleted once no account uses it.
    grant_dml("integration_credential")
    # Expand: nullable, so existing (simulated) accounts need nothing.
    op.add_column("integration_account", sa.Column("credential_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_integration_account_credential",
        "integration_account",
        "integration_credential",
        ["organization_id", "credential_id"],
        ["organization_id", "id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_integration_account_credential", "integration_account", type_="foreignkey"
    )
    op.drop_column("integration_account", "credential_id")
    op.drop_index(
        op.f("ix_integration_credential_organization_id"), table_name="integration_credential"
    )
    op.drop_table("integration_credential")
