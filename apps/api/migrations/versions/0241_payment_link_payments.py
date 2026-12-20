"""payment link payments

Payments recorded against a payment link (backlog P.1.2): ``payment_link_payment``, one
per payment, unique per brand by the bank's reference number, each pointing at the
first-party order it was stored as. ``customer_order.source`` may now be ``paylink``.
Expand only; no DELETE grant (a mistake is undone, never deleted).

Revision ID: 0241
Revises: 0240
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0241"
down_revision = "0240"
branch_labels = None
depends_on = None

OLD_SOURCES = "source IN ('api', 'csv', 'demo')"
SOURCES = "source IN ('api', 'csv', 'demo', 'paylink')"


def _order_sources(allowed: str) -> None:
    op.drop_constraint(op.f("ck_customer_order_source_valid"), "customer_order", type_="check")
    op.create_check_constraint(op.f("ck_customer_order_source_valid"), "customer_order", allowed)


def upgrade() -> None:
    op.create_table(
        "payment_link_payment",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("link_id", sa.Uuid(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reference", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("recorded_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undone_by", sa.Uuid(), nullable=True),
        sa.Column("undone_reason", sa.String(length=200), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(status = 'undone') = (undone_at IS NOT NULL)",
            name=op.f("ck_payment_link_payment_undone_when"),
        ),
        sa.CheckConstraint("currency = 'INR'", name=op.f("ck_payment_link_payment_currency_inr")),
        sa.CheckConstraint(
            "reference ~ '^[A-Z0-9]+$'", name=op.f("ck_payment_link_payment_reference_format")
        ),
        sa.CheckConstraint(
            "source IN ('manual')", name=op.f("ck_payment_link_payment_source_valid")
        ),
        sa.CheckConstraint(
            "status <> 'undone' OR undone_reason IS NOT NULL",
            name=op.f("ck_payment_link_payment_undone_why"),
        ),
        sa.CheckConstraint(
            "status IN ('counted', 'undone')", name=op.f("ck_payment_link_payment_status_valid")
        ),
        sa.CheckConstraint(
            "amount_minor BETWEEN 100 AND 100000000000",
            name=op.f("ck_payment_link_payment_amount_range"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "link_id"],
            ["payment_link.organization_id", "payment_link.brand_id", "payment_link.id"],
            name=op.f("fk_payment_link_payment_organization_id_brand_id_link_id_payment_link"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            name=op.f("fk_payment_link_payment_organization_id_order_id_customer_order"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment_link_payment")),
        sa.UniqueConstraint("order_id", name=op.f("uq_payment_link_payment_order_id")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "reference",
            name=op.f("uq_payment_link_payment_organization_id_brand_id_reference"),
        ),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_payment_link_payment_organization_id_id")
        ),
    )
    op.create_index(
        "ix_payment_link_payment_link", "payment_link_payment", ["link_id", "paid_at"], unique=False
    )
    op.create_index(
        op.f("ix_payment_link_payment_organization_id"),
        "payment_link_payment",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("payment_link_payment")
    grant_purge("payment_link_payment")
    grant_dml("payment_link_payment", delete=False)
    _order_sources(SOURCES)


def downgrade() -> None:
    # Orders made from recorded payments are revenue already reported; refuse rather than
    # lose them.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM customer_order WHERE source = 'paylink') THEN "
        "RAISE EXCEPTION 'orders from payment links exist; remove them first'; "
        "END IF; END $$"
    )
    _order_sources(OLD_SOURCES)
    op.drop_index(
        op.f("ix_payment_link_payment_organization_id"), table_name="payment_link_payment"
    )
    op.drop_index("ix_payment_link_payment_link", table_name="payment_link_payment")
    op.drop_table("payment_link_payment")
