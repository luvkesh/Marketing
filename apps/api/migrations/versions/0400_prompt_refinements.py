"""prompt refinements

"Refine my prompt" on the text boxes whose words go to the AI (owner, 2026-12-22): the prompt
writer rewrites a person's words as a clear instruction for the AI that makes a picture, a
video or a post. ``prompt_refinement`` keeps each ask, the person's words as given and the
writer's answer, which the text box offers back.

Revision ID: 0400
Revises: 0395
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0400"
down_revision = "0395"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prompt_refinement",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(length=10), nullable=False),
        sa.Column("words", sa.Text(), nullable=False),
        sa.Column("links", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("pictures", sa.Integer(), nullable=False),
        sa.Column("videos", sa.Integer(), nullable=False),
        sa.Column("max_length", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("prompt", sa.Text(), nullable=True),
        sa.Column("said", sa.String(length=500), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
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
            "purpose IN ('picture', 'video', 'post', 'general')",
            name=op.f("ck_prompt_refinement_purpose_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'working', 'done', 'failed')",
            name=op.f("ck_prompt_refinement_status_valid"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_prompt_refinement_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'done' OR (prompt IS NOT NULL AND agent_execution_id IS NOT NULL)",
            name=op.f("ck_prompt_refinement_done_has_prompt"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_prompt_refinement_failed_says_why"),
        ),
        sa.CheckConstraint(
            "(status IN ('done', 'failed')) = (finished_at IS NOT NULL)",
            name=op.f("ck_prompt_refinement_finished_has_time"),
        ),
        sa.CheckConstraint(
            "max_length BETWEEN 20 AND 4000", name=op.f("ck_prompt_refinement_max_length_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_prompt_refinement_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_prompt_refinement_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f(
                "fk_prompt_refinement_organization_id_workflow_instance_id_workflow_instance"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_prompt_refinement_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prompt_refinement")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_prompt_refinement_organization_id_brand_id_id"),
        ),
    )
    op.create_index("ix_prompt_refinement_brand", "prompt_refinement", ["brand_id", "created_at"])
    op.create_index(
        op.f("ix_prompt_refinement_organization_id"), "prompt_refinement", ["organization_id"]
    )
    enable_tenant_rls("prompt_refinement")
    grant_purge("prompt_refinement")
    # An ask moves on (requested → working → done, or failed) and is never deleted.
    grant_dml("prompt_refinement", delete=False)


def downgrade() -> None:
    # Text boxes then have no Refine button to offer.
    op.drop_index(op.f("ix_prompt_refinement_organization_id"), table_name="prompt_refinement")
    op.drop_index("ix_prompt_refinement_brand", table_name="prompt_refinement")
    op.drop_table("prompt_refinement")
