"""research business drafts

During setup the business profiler reads the new business's own site and proposes its setup
answers, goals and likely competitors. ``research_business_draft`` keeps each run and the
agent's answer, which setup shows filled in for the person to edit and save. One per site
read; at most one per brand is waiting or drafting at a time.

Revision ID: 0310
Revises: 0260
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0310"
down_revision = "0260"
branch_labels = None
depends_on = None

OPEN = "status IN ('requested', 'drafting')"


def upgrade() -> None:
    op.create_table(
        "research_business_draft",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_read_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("proposal", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_research_business_draft_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "status <> 'proposed' OR agent_execution_id IS NOT NULL",
            name=op.f("ck_research_business_draft_proposed_has_run"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'drafting', 'proposed', 'failed')",
            name=op.f("ck_research_business_draft_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f(
                "fk_research_business_draft_organization_id_agent_execution_id_agent_execution"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_research_business_draft_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_read_id"],
            [
                "research_site_read.organization_id",
                "research_site_read.brand_id",
                "research_site_read.id",
            ],
            name=op.f(
                "fk_research_business_draft_organization_id_brand_id_site_read_id_research_site_read"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f(
                "fk_research_business_draft_organization_id_workflow_instance_id_workflow_instance"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_research_business_draft_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_business_draft")),
        sa.UniqueConstraint("site_read_id", name=op.f("uq_research_business_draft_site_read_id")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_research_business_draft_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_research_business_draft_brand",
        "research_business_draft",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_business_draft_organization_id"),
        "research_business_draft",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_research_business_draft_open",
        "research_business_draft",
        ["organization_id", "brand_id"],
        unique=True,
        postgresql_where=sa.text(OPEN),
    )
    enable_tenant_rls("research_business_draft")
    grant_purge("research_business_draft")
    # A request moves on (requested → drafting → proposed, or failed) and is never deleted.
    grant_dml("research_business_draft", delete=False)


def downgrade() -> None:
    # Setup falls back to the answers code reads from the site.
    op.drop_index(
        "uq_research_business_draft_open",
        table_name="research_business_draft",
        postgresql_where=sa.text(OPEN),
    )
    op.drop_index(
        op.f("ix_research_business_draft_organization_id"), table_name="research_business_draft"
    )
    op.drop_index("ix_research_business_draft_brand", table_name="research_business_draft")
    op.drop_table("research_business_draft")
