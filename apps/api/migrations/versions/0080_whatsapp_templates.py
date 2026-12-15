"""whatsapp templates

``whatsapp_template`` (backlog 6.6.1): the message templates of a brand's WhatsApp Business
accounts, one name in one language each. Ours are made from approved creative and submitted
for Meta's review through the Action Gateway; the account's sync mirrors every template and
its review status. Rows are never deleted (a template Meta no longer lists is marked
``deleted``). Expand only.

Revision ID: 0080
Revises: 0079
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "whatsapp_template",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("adaptation_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("language", sa.String(length=15), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("components", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("platform_status", sa.String(length=30), nullable=True),
        sa.Column("platform_ref", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "NOT status IN ('pending', 'approved', 'rejected', 'paused', 'disabled', 'deleted') OR platform_ref IS NOT NULL",
            name=op.f("ck_whatsapp_template_reviewed_has_ref"),
        ),
        sa.CheckConstraint(
            "NOT status IN ('queued', 'awaiting_approval', 'unknown') OR requested_by IS NOT NULL",
            name=op.f("ck_whatsapp_template_sent_by_a_person"),
        ),
        sa.CheckConstraint(
            "category IN ('MARKETING', 'UTILITY', 'AUTHENTICATION')",
            name=op.f("ck_whatsapp_template_category_valid"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_whatsapp_template_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(components) = 'array'", name=op.f("ck_whatsapp_template_components_list")
        ),
        sa.CheckConstraint(
            "name ~ '^[a-z0-9_]+$'", name=op.f("ck_whatsapp_template_name_valid")
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'awaiting_approval', 'unknown', 'pending', 'approved', 'rejected', 'paused', 'disabled', 'deleted', 'failed')",
            name=op.f("ck_whatsapp_template_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL",
            name=op.f("ck_whatsapp_template_says_why"),
        ),
        sa.CheckConstraint(
            "(adaptation_id IS NULL) = (requested_by IS NULL)",
            name=op.f("ck_whatsapp_template_ours_or_mirrored"),
        ),
        sa.CheckConstraint(
            "attempts BETWEEN 0 AND 5", name=op.f("ck_whatsapp_template_attempts_range")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_whatsapp_template_organization_id_action_request_id_action_request"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name=op.f(
                "fk_whatsapp_template_organization_id_brand_id_adaptation_id_channel_adaptation"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_whatsapp_template_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_whatsapp_template_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_whatsapp_template_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_whatsapp_template")),
        sa.UniqueConstraint(
            "integration_account_id",
            "platform_ref",
            name=op.f("uq_whatsapp_template_integration_account_id_platform_ref"),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_whatsapp_template_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_whatsapp_template_account",
        "whatsapp_template",
        ["integration_account_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_whatsapp_template_organization_id"),
        "whatsapp_template",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_whatsapp_template_name",
        "whatsapp_template",
        ["integration_account_id", "name", "language"],
        unique=True,
        postgresql_where="status <> 'failed'",
    )
    enable_tenant_rls("whatsapp_template")
    grant_purge("whatsapp_template")
    grant_dml("whatsapp_template", delete=False)


def downgrade() -> None:
    op.drop_index(
        "uq_whatsapp_template_name",
        table_name="whatsapp_template",
        postgresql_where="status <> 'failed'",
    )
    op.drop_index(op.f("ix_whatsapp_template_organization_id"), table_name="whatsapp_template")
    op.drop_index("ix_whatsapp_template_account", table_name="whatsapp_template")
    op.drop_table("whatsapp_template")
