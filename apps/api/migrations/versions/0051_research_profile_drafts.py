"""research profile drafts

A person can ask the brand profiler for guideline proposals from a read of the brand's own
website (backlog 3.2.1). ``research_profile_draft`` keeps each request, the agent's summary,
gaps and proposals; each proposal is also an AI-proposed guideline section that a person
confirms or rejects. At most one request per brand is waiting or drafting at a time.

Revision ID: 0051
Revises: 0050
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None

OPEN = "status IN ('requested', 'drafting')"


def upgrade() -> None:
    op.create_table(
        "research_profile_draft",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_read_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("gaps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confidence", sa.String(length=6), nullable=True),
        sa.Column("proposals", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            name=op.f("ck_research_profile_draft_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "status <> 'proposed' OR agent_execution_id IS NOT NULL",
            name=op.f("ck_research_profile_draft_proposed_has_run"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'drafting', 'proposed', 'failed')",
            name=op.f("ck_research_profile_draft_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f(
                "fk_research_profile_draft_organization_id_agent_execution_id_agent_execution"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_research_profile_draft_organization_id_brand_id_brand"),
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
                "fk_research_profile_draft_organization_id_brand_id_site_read_id_research_site_read"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f(
                "fk_research_profile_draft_organization_id_workflow_instance_id_workflow_instance"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_research_profile_draft_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_profile_draft")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_research_profile_draft_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_research_profile_draft_brand",
        "research_profile_draft",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_research_profile_draft_organization_id"),
        "research_profile_draft",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_research_profile_draft_open",
        "research_profile_draft",
        ["organization_id", "brand_id"],
        unique=True,
        postgresql_where=sa.text(OPEN),
    )
    enable_tenant_rls("research_profile_draft")
    grant_purge("research_profile_draft")
    # A request moves on (requested → drafting → proposed, or failed) and is never deleted.
    grant_dml("research_profile_draft", delete=False)


def downgrade() -> None:
    # The proposals stay on the Guidelines page; only the requests that made them go.
    op.drop_index(
        "uq_research_profile_draft_open",
        table_name="research_profile_draft",
        postgresql_where=sa.text(OPEN),
    )
    op.drop_index(
        op.f("ix_research_profile_draft_organization_id"), table_name="research_profile_draft"
    )
    op.drop_index("ix_research_profile_draft_brand", table_name="research_profile_draft")
    op.drop_table("research_profile_draft")
