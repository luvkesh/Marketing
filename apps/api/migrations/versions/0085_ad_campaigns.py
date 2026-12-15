"""ad campaigns and decisions

``ad_campaign`` (backlog 7.4.1): a paid campaign on one of the brand's ad accounts, drafted
from approved creative with its objective, hypothesis, KPI, budget, days and audience, and
its policy checks. ``ad_decision``: each change to a campaign, its launch first, with a
rationale, data refs and the outcome it expects; the observed outcome is filled in later.
Neither is ever deleted. Expand only.

Revision ID: 0085
Revises: 0084
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column[sa.DateTime]]:
    return [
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
    ]


def upgrade() -> None:
    op.create_table(
        "ad_campaign",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("adaptation_id", sa.Uuid(), nullable=False),
        sa.Column("campaign_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("objective", sa.String(length=60), nullable=False),
        sa.Column("hypothesis", sa.String(length=1000), nullable=False),
        sa.Column("kpi_key", sa.String(length=80), nullable=False),
        sa.Column("audience", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("budget_kind", sa.String(length=10), nullable=False),
        sa.Column("budget_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("first_day", sa.Date(), nullable=False),
        sa.Column("last_day", sa.Date(), nullable=False),
        sa.Column("time_zone", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("campaign_key", sa.String(length=120), nullable=False),
        sa.Column("platform_ref", sa.String(length=300), nullable=True),
        sa.Column("checks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('draft', 'launching', 'active', 'paused', 'ended', 'failed', 'cancelled')",
            name=op.f("ck_ad_campaign_status_valid"),
        ),
        sa.CheckConstraint(
            "budget_kind IN ('daily', 'lifetime')", name=op.f("ck_ad_campaign_budget_kind_valid")
        ),
        sa.CheckConstraint(
            "budget_minor > 0 AND budget_minor <= 1000000000000000",
            name=op.f("ck_ad_campaign_budget_range"),
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name=op.f("ck_ad_campaign_currency_format")),
        sa.CheckConstraint("last_day >= first_day", name=op.f("ck_ad_campaign_days_ordered")),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_ad_campaign_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(audience) = 'object'", name=op.f("ck_ad_campaign_audience_object")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(checks) = 'array'", name=op.f("ck_ad_campaign_checks_list")
        ),
        sa.CheckConstraint(
            "char_length(btrim(hypothesis)) >= 10", name=op.f("ck_ad_campaign_hypothesis_stated")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_ad_campaign_version_positive")),
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
            name=op.f("ck_ad_campaign_cancelled_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_ad_campaign_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ad_campaign_organization_id_brand_id_brand"),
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
                "fk_ad_campaign_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name=op.f("fk_ad_campaign_organization_id_brand_id_adaptation_id_channel_adaptation"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "campaign_id"],
            ["campaign.organization_id", "campaign.brand_id", "campaign.id"],
            name=op.f("fk_ad_campaign_organization_id_brand_id_campaign_id_campaign"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ad_campaign")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_ad_campaign_organization_id_brand_id_id"),
        ),
        sa.UniqueConstraint("campaign_key", name=op.f("uq_ad_campaign_campaign_key")),
        sa.UniqueConstraint(
            "integration_account_id",
            "platform_ref",
            name=op.f("uq_ad_campaign_integration_account_id_platform_ref"),
        ),
    )
    op.create_index(op.f("ix_ad_campaign_organization_id"), "ad_campaign", ["organization_id"])
    op.create_index(
        "ix_ad_campaign_brand", "ad_campaign", ["organization_id", "brand_id", "created_at"]
    )
    enable_tenant_rls("ad_campaign")
    grant_purge("ad_campaign")
    grant_dml("ad_campaign", delete=False)

    op.create_table(
        "ad_decision",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("ad_campaign_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("change", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rationale", sa.String(length=2000), nullable=False),
        sa.Column("data_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("expected_outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("observed_outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("proposed_by_type", sa.String(length=10), nullable=False),
        sa.Column("proposed_by_ref", sa.String(length=200), nullable=False),
        sa.Column("evaluate_after", sa.Date(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "kind IN ('launch', 'budget_change', 'pause', 'resume', 'creative_swap', "
            "'audience_change')",
            name=op.f("ck_ad_decision_kind_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'requested', 'executed', 'evaluated', 'rejected', "
            "'failed', 'withdrawn')",
            name=op.f("ck_ad_decision_status_valid"),
        ),
        sa.CheckConstraint(
            "proposed_by_type IN ('user', 'agent')", name=op.f("ck_ad_decision_proposer_valid")
        ),
        sa.CheckConstraint(
            "char_length(btrim(rationale)) >= 10", name=op.f("ck_ad_decision_rationale_stated")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(data_refs) = 'array' AND jsonb_array_length(data_refs) BETWEEN 1 AND 20",
            name=op.f("ck_ad_decision_data_refs_given"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(expected_outcome) = 'object'"
            " AND expected_outcome ? 'kpi_key' AND expected_outcome ? 'within_days'",
            name=op.f("ck_ad_decision_expected_outcome_given"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(change) = 'object'", name=op.f("ck_ad_decision_change_object")
        ),
        sa.CheckConstraint(
            "status <> 'evaluated' OR observed_outcome IS NOT NULL",
            name=op.f("ck_ad_decision_evaluated_observed"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ad_decision_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
            name=op.f("fk_ad_decision_organization_id_brand_id_ad_campaign_id_ad_campaign"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_ad_decision_organization_id_action_request_id_action_request"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ad_decision")),
    )
    op.create_index(op.f("ix_ad_decision_organization_id"), "ad_decision", ["organization_id"])
    op.create_index("ix_ad_decision_campaign", "ad_decision", ["ad_campaign_id", "created_at"])
    enable_tenant_rls("ad_decision")
    grant_purge("ad_decision")
    grant_dml("ad_decision", delete=False)


def downgrade() -> None:
    op.drop_table("ad_decision")
    op.drop_table("ad_campaign")
