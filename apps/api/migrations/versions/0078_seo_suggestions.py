"""seo suggestions

``seo_suggestion`` (backlog 6.3.4): a person's request for the SEO strategist, the input it
was given (the pages' fields and the evidence about them, as they were) and its proposals,
each waiting for a person to accept it into a site change draft. Expand only.

Revision ID: 0078
Revises: 0077
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "seo_suggestion",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("gaps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confidence", sa.String(length=6), nullable=True),
        sa.Column("proposals", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_seo_suggestion_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'answered' OR agent_execution_id IS NOT NULL",
            name=op.f("ck_seo_suggestion_answered_has_run"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_seo_suggestion_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'analysing', 'answered', 'failed')",
            name=op.f("ck_seo_suggestion_status_valid"),
        ),
        sa.CheckConstraint("pages BETWEEN 1 AND 10", name=op.f("ck_seo_suggestion_pages_range")),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_seo_suggestion_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            name=op.f("fk_seo_suggestion_organization_id_brand_id_site_id_site"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_seo_suggestion_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f("fk_seo_suggestion_organization_id_workflow_instance_id_workflow_instance"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_seo_suggestion_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_seo_suggestion")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_seo_suggestion_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_seo_suggestion_organization_id"),
        "seo_suggestion",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_seo_suggestion_site", "seo_suggestion", ["site_id", "created_at"], unique=False
    )
    enable_tenant_rls("seo_suggestion")
    grant_purge("seo_suggestion")
    grant_dml("seo_suggestion", delete=False)


def downgrade() -> None:
    op.drop_index("ix_seo_suggestion_site", table_name="seo_suggestion")
    op.drop_index(op.f("ix_seo_suggestion_organization_id"), table_name="seo_suggestion")
    op.drop_table("seo_suggestion")
