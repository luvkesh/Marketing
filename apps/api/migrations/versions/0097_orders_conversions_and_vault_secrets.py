"""orders, conversions and vault secrets

First-party orders and conversions (backlog 7.6.1, OD-19): ``customer_order`` (``order`` is an
SQL keyword), ``order_refund`` and ``conversion``, each unique per organization by its
``dedup_key``; and ``vault_secret`` (ADR-023), the sealed keys we make ourselves: a brand's
ingestion key and the organization's customer reference key. The app role may change only
what is meant to change: an order's refunded total, a key's retirement. Expand only.

Revision ID: 0097
Revises: 0096
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import APP_ROLE, enable_tenant_rls, grant_dml, grant_purge

revision = "0097"
down_revision = "0096"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversion",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("dedup_key", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value_minor", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("customer_ref", sa.String(length=64), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("received_with", sa.Uuid(), nullable=True),
        sa.Column("imported_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'",
            name=op.f("ck_conversion_currency_format"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_conversion_realm_valid")
        ),
        sa.CheckConstraint("name ~ '^[a-z][a-z0-9_]*$'", name=op.f("ck_conversion_name_format")),
        sa.CheckConstraint(
            "source <> 'demo' OR data_realm = 'demo'", name=op.f("ck_conversion_demo_is_demo")
        ),
        sa.CheckConstraint(
            "source IN ('api', 'csv', 'demo')", name=op.f("ck_conversion_source_valid")
        ),
        sa.CheckConstraint(
            "(value_minor IS NULL) = (currency IS NULL)",
            name=op.f("ck_conversion_value_has_currency"),
        ),
        sa.CheckConstraint("length(external_id) > 0", name=op.f("ck_conversion_external_id_given")),
        sa.CheckConstraint(
            "value_minor IS NULL OR value_minor BETWEEN 0 AND 1000000000000000",
            name=op.f("ck_conversion_value_range"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_conversion_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversion")),
        sa.UniqueConstraint(
            "organization_id", "dedup_key", name=op.f("uq_conversion_organization_id_dedup_key")
        ),
        sa.UniqueConstraint("organization_id", "id", name=op.f("uq_conversion_organization_id_id")),
    )
    op.create_index(
        op.f("ix_conversion_organization_id"), "conversion", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_conversion_window",
        "conversion",
        ["organization_id", "brand_id", "data_realm", "occurred_at"],
        unique=False,
    )
    op.create_table(
        "customer_order",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("dedup_key", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("value_minor", sa.BigInteger(), nullable=False),
        sa.Column("refunded_minor", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("margin_minor", sa.BigInteger(), nullable=True),
        sa.Column("customer_ref", sa.String(length=64), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("received_with", sa.Uuid(), nullable=True),
        sa.Column("imported_by", sa.Uuid(), nullable=True),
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
            "currency ~ '^[A-Z]{3}$'", name=op.f("ck_customer_order_currency_format")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_customer_order_realm_valid")
        ),
        sa.CheckConstraint(
            "source <> 'demo' OR data_realm = 'demo'", name=op.f("ck_customer_order_demo_is_demo")
        ),
        sa.CheckConstraint(
            "source IN ('api', 'csv', 'demo')", name=op.f("ck_customer_order_source_valid")
        ),
        sa.CheckConstraint(
            "length(external_id) > 0", name=op.f("ck_customer_order_external_id_given")
        ),
        sa.CheckConstraint(
            "margin_minor IS NULL OR margin_minor BETWEEN -1000000000000000 AND 1000000000000000",
            name=op.f("ck_customer_order_margin_range"),
        ),
        sa.CheckConstraint(
            "refunded_minor BETWEEN 0 AND value_minor",
            name=op.f("ck_customer_order_refunds_within_value"),
        ),
        sa.CheckConstraint(
            "value_minor BETWEEN 0 AND 1000000000000000", name=op.f("ck_customer_order_value_range")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_customer_order_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_order")),
        sa.UniqueConstraint(
            "organization_id", "dedup_key", name=op.f("uq_customer_order_organization_id_dedup_key")
        ),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_customer_order_organization_id_id")
        ),
    )
    op.create_index(
        op.f("ix_customer_order_organization_id"),
        "customer_order",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_customer_order_window",
        "customer_order",
        ["organization_id", "brand_id", "data_realm", "ordered_at"],
        unique=False,
    )
    op.create_table(
        "vault_secret",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=True),
        sa.Column("purpose", sa.String(length=20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("usable_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("key_provider", sa.String(length=20), nullable=False),
        sa.Column("key_id", sa.String(length=300), nullable=False),
        sa.Column("wrapped_key", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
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
            "(purpose = 'ingestion_key') = (brand_id IS NOT NULL)",
            name=op.f("ck_vault_secret_brand_fits_purpose"),
        ),
        sa.CheckConstraint(
            "key_provider IN ('aws_kms', 'local')", name=op.f("ck_vault_secret_key_provider_valid")
        ),
        sa.CheckConstraint(
            "purpose IN ('ingestion_key', 'customer_ref_key')",
            name=op.f("ck_vault_secret_purpose_valid"),
        ),
        sa.CheckConstraint(
            "status = 'retired' OR usable_until IS NULL",
            name=op.f("ck_vault_secret_active_has_no_end"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'retired')", name=op.f("ck_vault_secret_status_valid")
        ),
        sa.CheckConstraint("octet_length(nonce) = 12", name=op.f("ck_vault_secret_nonce_length")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_vault_secret_version_positive")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_vault_secret_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vault_secret")),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_vault_secret_organization_id_id")
        ),
    )
    op.create_index(
        op.f("ix_vault_secret_organization_id"), "vault_secret", ["organization_id"], unique=False
    )
    op.create_index(
        "uq_vault_secret_active_brand",
        "vault_secret",
        ["organization_id", "purpose", "brand_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active' AND brand_id IS NOT NULL"),
    )
    op.create_index(
        "uq_vault_secret_active_org",
        "vault_secret",
        ["organization_id", "purpose"],
        unique=True,
        postgresql_where=sa.text("status = 'active' AND brand_id IS NULL"),
    )
    op.create_table(
        "order_refund",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "amount_minor BETWEEN 1 AND 1000000000000000", name=op.f("ck_order_refund_amount_range")
        ),
        sa.CheckConstraint(
            "length(external_id) > 0", name=op.f("ck_order_refund_external_id_given")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            name=op.f("fk_order_refund_organization_id_order_id_customer_order"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_refund")),
        sa.UniqueConstraint(
            "order_id", "external_id", name=op.f("uq_order_refund_order_id_external_id")
        ),
    )
    op.create_index(
        op.f("ix_order_refund_organization_id"), "order_refund", ["organization_id"], unique=False
    )

    for table in ("conversion", "customer_order", "order_refund", "vault_secret"):
        enable_tenant_rls(table)
        grant_purge(table)
    grant_dml("conversion", append_only=True)
    grant_dml("order_refund", append_only=True)
    grant_dml("customer_order", append_only=True)
    grant_dml("vault_secret", append_only=True)
    # Received content never changes (a different one is refused); refunds raise the total.
    op.execute(f"GRANT UPDATE (refunded_minor, updated_at) ON customer_order TO {APP_ROLE}")
    # A key's sealed bytes never change; it is only retired.
    op.execute(
        f"GRANT UPDATE (status, retired_at, usable_until, updated_at) ON vault_secret TO {APP_ROLE}"
    )


def downgrade() -> None:
    op.drop_table("order_refund")
    op.drop_table("vault_secret")
    op.drop_table("customer_order")
    op.drop_table("conversion")
