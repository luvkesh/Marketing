"""integration credential

The credential vault (backlog 2.4.5): each integration account's platform sign-in, sealed
with its own KMS data key. Rows are replaced on sign-in or refresh and deleted on revoke.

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
    # The credential's composite FK needs (organization_id, id) unique on the account.
    op.create_unique_constraint(
        op.f("uq_integration_account_organization_id_id"),
        "integration_account",
        ["organization_id", "id"],
    )
    op.create_table(
        "integration_credential",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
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
            ["organization_id", "integration_account_id"],
            ["integration_account.organization_id", "integration_account.id"],
            name="fk_integration_credential_account",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_credential")),
        sa.UniqueConstraint(
            "integration_account_id",
            name=op.f("uq_integration_credential_integration_account_id"),
        ),
    )
    op.create_index(
        op.f("ix_integration_credential_organization_id"),
        "integration_credential",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("integration_credential")
    # Replaced on sign-in and refresh; deleted when the account is revoked.
    grant_dml("integration_credential")


def downgrade() -> None:
    op.drop_index(
        op.f("ix_integration_credential_organization_id"), table_name="integration_credential"
    )
    op.drop_table("integration_credential")
    op.drop_constraint(
        op.f("uq_integration_account_organization_id_id"), "integration_account", type_="unique"
    )
