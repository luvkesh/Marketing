"""qa reviews

``qa_review`` (backlog 4.4.1): each run of the deterministic checks on one version of a
brief or of master content (exactly one subject column, by type), its stage, outcome, every
check's result with findings naming the field and the rule, and the check versions that ran.
Append-only for the app role.

Revision ID: 0056
Revises: 0055
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "qa_review",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("subject_type", sa.String(length=20), nullable=False),
        sa.Column("content_brief_id", sa.Uuid(), nullable=True),
        sa.Column("master_content_id", sa.Uuid(), nullable=True),
        sa.Column("stage", sa.String(length=12), nullable=False),
        sa.Column("outcome", sa.String(length=10), nullable=False),
        sa.Column("checks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("check_versions", postgresql.ARRAY(sa.String(length=60)), nullable=False),
        sa.Column("requested_by_type", sa.String(length=10), nullable=False),
        sa.Column("requested_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(subject_type = 'content_brief') = (content_brief_id IS NOT NULL) AND (subject_type = 'master_content') = (master_content_id IS NOT NULL)",
            name=op.f("ck_qa_review_names_its_subject"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(checks) = 'array'", name=op.f("ck_qa_review_checks_listed")
        ),
        sa.CheckConstraint(
            "outcome IN ('passed', 'failed')", name=op.f("ck_qa_review_outcome_valid")
        ),
        sa.CheckConstraint(
            "requested_by_type IN ('user', 'agent', 'system')",
            name=op.f("ck_qa_review_requester_valid"),
        ),
        sa.CheckConstraint(
            "stage IN ('brief', 'draft', 'final', 'pre_publish')",
            name=op.f("ck_qa_review_stage_valid"),
        ),
        sa.CheckConstraint(
            "subject_type IN ('content_brief', 'master_content')",
            name=op.f("ck_qa_review_subject_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "content_brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
            name=op.f("fk_qa_review_organization_id_brand_id_content_brief_id_content_brief"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "master_content_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
            name=op.f("fk_qa_review_organization_id_brand_id_master_content_id_master_content"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_qa_review_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_qa_review")),
    )
    op.create_index(
        "ix_qa_review_brief", "qa_review", ["content_brief_id", "created_at"], unique=False
    )
    op.create_index(
        "ix_qa_review_master", "qa_review", ["master_content_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_qa_review_organization_id"), "qa_review", ["organization_id"], unique=False
    )
    enable_tenant_rls("qa_review")
    grant_purge("qa_review")
    grant_dml("qa_review", append_only=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_qa_review_organization_id"), table_name="qa_review")
    op.drop_index("ix_qa_review_master", table_name="qa_review")
    op.drop_index("ix_qa_review_brief", table_name="qa_review")
    op.drop_table("qa_review")
