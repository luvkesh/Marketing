"""community comments

``community_comment`` (backlog 5.6.1): a comment on one of the brand's posts as the
platform's sync reported it (the sync run keeps the raw response), its category (by a rule,
an agent or a person) and what the brand did about it. One row per account and platform
comment id, so a comment read twice stays one row. ``publication`` gains a unique
``(organization_id, brand_id, id)`` as the target of its brand-scoped reference. Never
deleted by the app.

Revision ID: 0063
Revises: 0062
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        op.f("uq_publication_organization_id_brand_id_id"),
        "publication",
        ["organization_id", "brand_id", "id"],
    )
    op.create_table(
        "community_comment",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("post_ref", sa.String(length=200), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=True),
        sa.Column("platform_comment_id", sa.String(length=200), nullable=False),
        sa.Column("parent_ref", sa.String(length=200), nullable=True),
        sa.Column("author_ref", sa.String(length=200), nullable=False),
        sa.Column("author_name", sa.String(length=200), nullable=False),
        sa.Column("text", sa.String(length=10000), nullable=False),
        sa.Column("commented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sync_run_id", sa.Uuid(), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=True),
        sa.Column("categorized_by", sa.String(length=10), nullable=True),
        sa.Column("escalated_because", sa.String(length=300), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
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
            "(category IS NULL) = (categorized_by IS NULL) AND (categorized_by IS NULL OR categorized_by IN ('rule', 'agent', 'person'))",
            name=op.f("ck_community_comment_categorized_by_valid"),
        ),
        sa.CheckConstraint(
            "category IS NULL OR category IN ('question', 'praise', 'complaint', 'spam', 'escalate')",
            name=op.f("ck_community_comment_category_valid"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_community_comment_realm_valid")
        ),
        sa.CheckConstraint(
            "status IN ('new', 'escalated', 'handled', 'dismissed')",
            name=op.f("ck_community_comment_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('handled', 'dismissed') OR decided_at IS NOT NULL",
            name=op.f("ck_community_comment_decision_has_time"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["app_user.id"], name=op.f("fk_community_comment_decided_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_community_comment_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
            name=op.f("fk_community_comment_organization_id_brand_id_publication_id_publication"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_community_comment_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "sync_run_id"],
            ["sync_run.organization_id", "sync_run.id"],
            name=op.f("fk_community_comment_organization_id_sync_run_id_sync_run"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_community_comment")),
        sa.UniqueConstraint(
            "integration_account_id",
            "platform_comment_id",
            name=op.f("uq_community_comment_integration_account_id_platform_comment_id"),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_community_comment_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_community_comment_brand_time",
        "community_comment",
        ["brand_id", "commented_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_community_comment_organization_id"),
        "community_comment",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("community_comment")
    grant_purge("community_comment")
    grant_dml("community_comment", delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_community_comment_organization_id"), table_name="community_comment")
    op.drop_index("ix_community_comment_brand_time", table_name="community_comment")
    op.drop_table("community_comment")
    op.drop_constraint(
        op.f("uq_publication_organization_id_brand_id_id"), "publication", type_="unique"
    )
