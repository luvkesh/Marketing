"""qa team runs

``qa_team_run``: one review of a draft version by the QA team (the checks, then the
Brand Guardian and the content critic in turn); each verdict is kept as an AI review.

Revision ID: 0395
Revises: 0237
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0395"
down_revision = "0237"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "qa_team_run",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("subject_type", sa.String(length=20), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("reviewers", postgresql.ARRAY(sa.String(length=60)), nullable=False),
        sa.Column("trigger", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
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
            name=op.f("ck_qa_team_run_finished_has_time"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(outcome) = 'object'", name=op.f("ck_qa_team_run_outcome_by_reviewer")
        ),
        sa.CheckConstraint(
            "cardinality(reviewers) >= 1", name=op.f("ck_qa_team_run_has_reviewers")
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_qa_team_run_failed_says_why"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'working', 'done', 'failed')",
            name=op.f("ck_qa_team_run_status_valid"),
        ),
        sa.CheckConstraint(
            "trigger IN ('asked', 'sent_to_qa', 'ai_notes')",
            name=op.f("ck_qa_team_run_trigger_valid"),
        ),
        sa.CheckConstraint(
            "subject_type IN ('master_content', 'channel_adaptation')",
            name=op.f("ck_qa_team_run_subject_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_qa_team_run_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_qa_team_run_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_qa_team_run")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_qa_team_run_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_qa_team_run_organization_id"), "qa_team_run", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_qa_team_run_version", "qa_team_run", ["version_id", "created_at"], unique=False
    )
    op.create_index(
        "uq_qa_team_run_open",
        "qa_team_run",
        ["version_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('requested', 'working')"),
    )
    enable_tenant_rls("qa_team_run")
    grant_purge("qa_team_run")
    grant_dml("qa_team_run", delete=False)


def downgrade() -> None:
    op.drop_index("uq_qa_team_run_open", table_name="qa_team_run")
    op.drop_index("ix_qa_team_run_version", table_name="qa_team_run")
    op.drop_index(op.f("ix_qa_team_run_organization_id"), table_name="qa_team_run")
    op.drop_table("qa_team_run")
