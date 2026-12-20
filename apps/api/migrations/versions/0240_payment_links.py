"""payment links

Tracked UPI payment links and QR codes (backlog EP.1): ``payment_payee`` (where a brand's
UPI payments go, one per brand), ``payment_link`` (one link per offer, post, message or
poster, with its own code) and ``payment_link_open_day`` (how often a link's page was
opened, per day). Expand only; no DELETE grants (links are archived, never removed).

``payments.manage`` (naming a brand's UPI ID) is a new owner-only permission, so the check
that keeps owner-only permissions out of custom roles names it too. No role could hold it
before: it did not exist.

Revision ID: 0240
Revises: 0225
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0240"
down_revision = "0225"
branch_labels = None
depends_on = None

TABLES = ("payment_payee", "payment_link", "payment_link_open_day")
OLD_OWNER_ONLY = (
    "'brand.site_read', 'budget.manage', 'ingestion_keys.manage', 'org.delete', 'org.export'"
)
OWNER_ONLY = (
    "'brand.site_read', 'budget.manage', 'ingestion_keys.manage', 'org.delete', 'org.export', "
    "'payments.manage'"
)


def _owner_only_check(permissions: str) -> None:
    op.drop_constraint(op.f("ck_custom_role_no_owner_only"), "custom_role", type_="check")
    op.create_check_constraint(
        op.f("ck_custom_role_no_owner_only"),
        "custom_role",
        f"NOT (permissions && ARRAY[{permissions}]::varchar[])",
    )


def upgrade() -> None:
    op.create_table(
        "payment_payee",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("upi_id", sa.String(length=255), nullable=False),
        sa.Column("payee_name", sa.String(length=99), nullable=False),
        sa.Column("merchant", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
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
            "upi_id ~ '^[a-z0-9][a-z0-9._-]*@[a-z][a-z0-9]*$'",
            name=op.f("ck_payment_payee_upi_id_format"),
        ),
        sa.CheckConstraint(
            "length(payee_name) > 0", name=op.f("ck_payment_payee_payee_name_given")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_payment_payee_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment_payee")),
        sa.UniqueConstraint(
            "organization_id", "brand_id", name=op.f("uq_payment_payee_organization_id_brand_id")
        ),
    )
    op.create_index(
        op.f("ix_payment_payee_organization_id"), "payment_payee", ["organization_id"], unique=False
    )
    op.create_table(
        "payment_link",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=8), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("placement", sa.String(length=12), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("note", sa.String(length=40), nullable=True),
        sa.Column("campaign_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_by", sa.Uuid(), nullable=True),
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
            "(status = 'archived') = (archived_at IS NOT NULL)",
            name=op.f("ck_payment_link_archived_when"),
        ),
        sa.CheckConstraint("code ~ '^[A-Z2-9]+$'", name=op.f("ck_payment_link_code_format")),
        sa.CheckConstraint("currency = 'INR'", name=op.f("ck_payment_link_currency_inr")),
        sa.CheckConstraint(
            "placement IN ('whatsapp', 'instagram', 'facebook', 'email', 'website', 'poster', 'other')",
            name=op.f("ck_payment_link_placement_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived')", name=op.f("ck_payment_link_status_valid")
        ),
        sa.CheckConstraint(
            "amount_minor IS NULL OR amount_minor BETWEEN 100 AND 100000000000",
            name=op.f("ck_payment_link_amount_range"),
        ),
        sa.CheckConstraint("length(name) > 0", name=op.f("ck_payment_link_name_given")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
            name=op.f("fk_payment_link_organization_id_brand_id_campaign_id_campaign"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_payment_link_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment_link")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_payment_link_organization_id_brand_id_id"),
        ),
        sa.UniqueConstraint(
            "organization_id", "code", name=op.f("uq_payment_link_organization_id_code")
        ),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_payment_link_organization_id_id")
        ),
    )
    op.create_index(
        "ix_payment_link_brand", "payment_link", ["brand_id", "status", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_payment_link_organization_id"), "payment_link", ["organization_id"], unique=False
    )
    op.create_table(
        "payment_link_open_day",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("link_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("opens", sa.Integer(), nullable=False),
        sa.CheckConstraint("opens >= 1", name=op.f("ck_payment_link_open_day_opens_counted")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "link_id"],
            ["payment_link.organization_id", "payment_link.brand_id", "payment_link.id"],
            name=op.f("fk_payment_link_open_day_organization_id_brand_id_link_id_payment_link"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("link_id", "day", name=op.f("pk_payment_link_open_day")),
    )
    op.create_index(
        op.f("ix_payment_link_open_day_organization_id"),
        "payment_link_open_day",
        ["organization_id"],
        unique=False,
    )
    for table in TABLES:
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)
    _owner_only_check(OWNER_ONLY)


def downgrade() -> None:
    _owner_only_check(OLD_OWNER_ONLY)
    op.drop_index(
        op.f("ix_payment_link_open_day_organization_id"), table_name="payment_link_open_day"
    )
    op.drop_table("payment_link_open_day")
    op.drop_index(op.f("ix_payment_link_organization_id"), table_name="payment_link")
    op.drop_index("ix_payment_link_brand", table_name="payment_link")
    op.drop_table("payment_link")
    op.drop_index(op.f("ix_payment_payee_organization_id"), table_name="payment_payee")
    op.drop_table("payment_payee")
