"""People ads bring (Form Funnel and Chat-Click Ads): ``ad_lead``, one row per lead from a
form in an ad or per WhatsApp chat started from a chat ad, as the brand's contact; and the
contact source ``ad_form`` for people a form ad brought. Expand only; the downgrade drops
the table and puts the old source check back NOT VALID (contacts already made from a form
ad stay).

Revision ID: 0466
Revises: 0465
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0466"
down_revision = "0465"
branch_labels = None
depends_on = None

SOURCE = "ck_contact_source_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(SOURCE), "contact", type_="check")
    op.create_check_constraint(
        op.f(SOURCE), "contact", "source IN ('manual', 'import', 'form', 'whatsapp', 'ad_form')"
    )
    op.create_table(
        "ad_lead",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("platform_lead_id", sa.String(length=200), nullable=False),
        sa.Column("ad_campaign_id", sa.Uuid(), nullable=True),
        sa.Column("ad_ref", sa.String(length=300), nullable=True),
        sa.Column("form_ref", sa.String(length=300), nullable=True),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("answers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("consented", sa.Boolean(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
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
        sa.CheckConstraint("kind IN ('form', 'chat')", name=op.f("ck_ad_lead_kind_valid")),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_ad_lead_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(answers) = 'object'", name=op.f("ck_ad_lead_answers_object")
        ),
        sa.CheckConstraint(
            "kind = 'form' OR consented IS NULL", name=op.f("ck_ad_lead_consent_from_form")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ad_lead_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_ad_lead_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
            name=op.f("fk_ad_lead_organization_id_brand_id_ad_campaign_id_ad_campaign"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
            name=op.f("fk_ad_lead_organization_id_brand_id_contact_id_contact"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ad_lead")),
        sa.UniqueConstraint(
            "integration_account_id",
            "platform_lead_id",
            name=op.f("uq_ad_lead_integration_account_id_platform_lead_id"),
        ),
    )
    op.create_index(
        op.f("ix_ad_lead_organization_id"), "ad_lead", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_ad_lead_campaign", "ad_lead", ["organization_id", "ad_campaign_id", "received_at"]
    )
    op.create_index("ix_ad_lead_brand", "ad_lead", ["organization_id", "brand_id", "received_at"])
    enable_tenant_rls("ad_lead")
    grant_purge("ad_lead")
    grant_dml("ad_lead", delete=False)


def downgrade() -> None:
    op.drop_table("ad_lead")
    op.drop_constraint(op.f(SOURCE), "contact", type_="check")
    op.execute(
        f"ALTER TABLE contact ADD CONSTRAINT {SOURCE} "
        "CHECK (source IN ('manual', 'import', 'form', 'whatsapp')) NOT VALID"
    )
