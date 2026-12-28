"""Ads that open a WhatsApp chat or a form inside the ad (Chat-Click Ads and Form Funnel).

``ad_campaign.destination_kind``: where its ads send people (website, whatsapp or
lead_form; website for every campaign so far). ``ad_campaign.destination_detail``: a chat
ad's greeting and ready questions, or a form ad's form and button.
``advertisement.lead_form_ref``: the platform's id of the form inside the ad, as read back.
Expand only; the downgrade drops the columns.

Revision ID: 0465
Revises: 0452
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0465"
down_revision = "0452"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ad_campaign",
        sa.Column(
            "destination_kind", sa.String(length=12), nullable=False, server_default="website"
        ),
    )
    op.add_column(
        "ad_campaign",
        sa.Column("destination_detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_ad_campaign_destination_kind_valid"),
        "ad_campaign",
        "destination_kind IN ('website', 'whatsapp', 'lead_form')",
    )
    op.create_check_constraint(
        op.f("ck_ad_campaign_destination_detail_object"),
        "ad_campaign",
        "destination_detail IS NULL OR jsonb_typeof(destination_detail) = 'object'",
    )
    op.add_column("advertisement", sa.Column("lead_form_ref", sa.String(length=300), nullable=True))


def downgrade() -> None:
    op.drop_column("advertisement", "lead_form_ref")
    op.drop_constraint(
        op.f("ck_ad_campaign_destination_detail_object"), "ad_campaign", type_="check"
    )
    op.drop_constraint(op.f("ck_ad_campaign_destination_kind_valid"), "ad_campaign", type_="check")
    op.drop_column("ad_campaign", "destination_detail")
    op.drop_column("ad_campaign", "destination_kind")
