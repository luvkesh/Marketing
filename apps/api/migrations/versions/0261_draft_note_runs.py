"""draft note runs

``draft_note_run``: one ask for the AI to handle the open notes on a draft; its changes
become a new version in its run's name.

Revision ID: 0261
Revises: 0295
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0261"
down_revision = "0295"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "draft_note_run",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("subject_type", sa.String(length=20), nullable=False),
        sa.Column("brief_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=True),
        sa.Column("format", sa.String(length=30), nullable=True),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("note_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("result_version_id", sa.Uuid(), nullable=True),
        sa.Column("outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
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
            "(status IN ('done', 'failed')) = (finished_at IS NOT NULL)",
            name=op.f("ck_draft_note_run_finished_has_time"),
        ),
        sa.CheckConstraint(
            "(subject_type = 'channel_adaptation') = (channel IS NOT NULL) AND (channel IS NULL) = (format IS NULL)",
            name=op.f("ck_draft_note_run_adaptation_names_its_format"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(outcome) = 'object'", name=op.f("ck_draft_note_run_outcome_by_note")
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_draft_note_run_failed_says_why"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'working', 'done', 'failed')",
            name=op.f("ck_draft_note_run_status_valid"),
        ),
        sa.CheckConstraint(
            "subject_type IN ('master_content', 'channel_adaptation')",
            name=op.f("ck_draft_note_run_subject_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_draft_note_run_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
            name=op.f("fk_draft_note_run_organization_id_brand_id_brief_id_content_brief"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_draft_note_run_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_draft_note_run_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_draft_note_run")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_draft_note_run_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_draft_note_run_organization_id"),
        "draft_note_run",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_draft_note_run_version", "draft_note_run", ["version_id", "created_at"], unique=False
    )
    op.create_index(
        "uq_draft_note_run_open",
        "draft_note_run",
        [
            "brief_id",
            "subject_type",
            sa.literal_column("coalesce(channel, '')"),
            sa.literal_column("coalesce(format, '')"),
        ],
        unique=True,
        postgresql_where=sa.text("status IN ('requested', 'working')"),
    )
    enable_tenant_rls("draft_note_run")
    grant_purge("draft_note_run")
    grant_dml("draft_note_run", delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_draft_note_run_organization_id"), table_name="draft_note_run")
    op.drop_index("ix_draft_note_run_version", table_name="draft_note_run")
    op.drop_index("uq_draft_note_run_open", table_name="draft_note_run")
    op.drop_table("draft_note_run")
