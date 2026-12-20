"""payments reported by a provider

Backlog P.1.4, first part: a brand's own Razorpay account reports payments by webhook.
``vault_secret`` gains the purpose ``payment_webhook_key`` (per brand, like an ingestion
key); ``payment_link.razorpay_qr_id`` names the QR code whose payments count on a link;
``payment_link_payment`` may have the source ``razorpay`` and the provider's payment id;
``payment_provider_event`` keeps each event once with what was done. Expand only.

Revision ID: 0242
Revises: 0241
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0242"
down_revision = "0241"
branch_labels = None
depends_on = None


def _check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
    op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, condition)


def upgrade() -> None:
    _check(
        "vault_secret",
        "purpose_valid",
        "purpose IN ('ingestion_key', 'customer_ref_key', 'payment_webhook_key')",
    )
    _check(
        "vault_secret",
        "brand_fits_purpose",
        "(purpose IN ('ingestion_key', 'payment_webhook_key')) = (brand_id IS NOT NULL)",
    )
    op.add_column("payment_link", sa.Column("razorpay_qr_id", sa.String(length=40), nullable=True))
    op.create_check_constraint(
        op.f("ck_payment_link_razorpay_qr_format"),
        "payment_link",
        "razorpay_qr_id IS NULL OR razorpay_qr_id ~ '^qr_[A-Za-z0-9]+$'",
    )
    op.create_index(
        "uq_payment_link_razorpay_qr",
        "payment_link",
        ["organization_id", "razorpay_qr_id"],
        unique=True,
        postgresql_where=sa.text("razorpay_qr_id IS NOT NULL"),
    )
    op.add_column(
        "payment_link_payment",
        sa.Column("provider_payment_id", sa.String(length=40), nullable=True),
    )
    op.create_index(
        "uq_payment_link_payment_provider_payment",
        "payment_link_payment",
        ["organization_id", "provider_payment_id"],
        unique=True,
        postgresql_where=sa.text("provider_payment_id IS NOT NULL"),
    )
    _check("payment_link_payment", "source_valid", "source IN ('manual', 'razorpay')")
    op.create_table(
        "payment_provider_event",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("event", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("detail", sa.String(length=200), nullable=True),
        sa.Column("payment_id", sa.Uuid(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "provider IN ('razorpay')", name=op.f("ck_payment_provider_event_provider_valid")
        ),
        sa.CheckConstraint(
            "outcome IN ('counted', 'already_counted', 'unmatched', 'ignored', 'refused')",
            name=op.f("ck_payment_provider_event_outcome_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_payment_provider_event_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment_provider_event")),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            "event_id",
            name=op.f("uq_payment_provider_event_organization_id_provider_event_id"),
        ),
    )
    op.create_index(
        "ix_payment_provider_event_brand",
        "payment_provider_event",
        ["brand_id", "received_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_payment_provider_event_organization_id"),
        "payment_provider_event",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("payment_provider_event")
    grant_dml("payment_provider_event", delete=False)
    grant_purge("payment_provider_event")


def downgrade() -> None:
    bind = op.get_bind()
    used = bind.execute(
        sa.text(
            "SELECT (SELECT count(*) FROM payment_link_payment WHERE source = 'razorpay') + "
            "(SELECT count(*) FROM vault_secret WHERE purpose = 'payment_webhook_key')"
        )
    ).scalar_one()
    if used:
        raise RuntimeError(
            "payments reported by Razorpay or webhook secrets exist: remove them before "
            "downgrading (they cannot be kept by the older schema)"
        )
    op.drop_table("payment_provider_event")
    _check("payment_link_payment", "source_valid", "source IN ('manual')")
    op.drop_index("uq_payment_link_payment_provider_payment", table_name="payment_link_payment")
    op.drop_column("payment_link_payment", "provider_payment_id")
    op.drop_index("uq_payment_link_razorpay_qr", table_name="payment_link")
    op.drop_constraint(op.f("ck_payment_link_razorpay_qr_format"), "payment_link", type_="check")
    op.drop_column("payment_link", "razorpay_qr_id")
    _check(
        "vault_secret", "brand_fits_purpose", "(purpose = 'ingestion_key') = (brand_id IS NOT NULL)"
    )
    _check("vault_secret", "purpose_valid", "purpose IN ('ingestion_key', 'customer_ref_key')")
