"""translation runs

``translation_run``: one ask for the translator agent to draft a language version (backlog
L.4). ``content_translation.author_execution_id``: a version the agent drafted names its run
instead of a person.

Revision ID: 0366
Revises: 0365
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0366"
down_revision = "0365"
branch_labels = None
depends_on = None

_LANGUAGES = (
    "'en-IN', 'hi-IN', 'ta-IN', 'te-IN', 'bn-IN', 'mr-IN', 'gu-IN', 'kn-IN', 'ml-IN', "
    "'pa-IN', 'or-IN', 'as-IN', 'ur-IN'"
)


def upgrade() -> None:
    op.add_column("content_translation", sa.Column("author_execution_id", sa.Uuid()))
    op.alter_column("content_translation", "author_user_id", nullable=True)
    op.create_check_constraint(
        op.f("ck_content_translation_one_author"),
        "content_translation",
        "(author_user_id IS NULL) <> (author_execution_id IS NULL)",
    )
    op.create_foreign_key(
        "fk_content_translation_author_execution",
        "content_translation",
        "agent_execution",
        ["organization_id", "author_execution_id"],
        ["organization_id", "id"],
    )
    op.create_table(
        "translation_run",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("adaptation_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=10), nullable=False),
        sa.Column("market_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("result_translation_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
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
            f"language IN ({_LANGUAGES})", name=op.f("ck_translation_run_language_valid")
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'working', 'done', 'failed')",
            name=op.f("ck_translation_run_status_valid"),
        ),
        sa.CheckConstraint(
            "(status IN ('done', 'failed')) = (finished_at IS NOT NULL)",
            name=op.f("ck_translation_run_finished_has_time"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_translation_run_failed_says_why"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_translation_run_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name="fk_translation_run_adaptation",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "market_id"],
            ["market.organization_id", "market.brand_id", "market.id"],
            name="fk_translation_run_market",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name="fk_translation_run_execution",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_translation_run_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_translation_run")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_translation_run_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_translation_run_organization_id"), "translation_run", ["organization_id"]
    )
    op.create_index(
        "ix_translation_run_adaptation", "translation_run", ["adaptation_id", "created_at"]
    )
    op.create_index(
        "uq_translation_run_open",
        "translation_run",
        ["adaptation_id", "language", "market_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('requested', 'working')"),
        postgresql_nulls_not_distinct=True,
    )
    enable_tenant_rls("translation_run")
    grant_purge("translation_run")
    grant_dml("translation_run", delete=False)


def downgrade() -> None:
    op.drop_index("uq_translation_run_open", table_name="translation_run")
    op.drop_index("ix_translation_run_adaptation", table_name="translation_run")
    op.drop_index(op.f("ix_translation_run_organization_id"), table_name="translation_run")
    op.drop_table("translation_run")
    # Versions the agent drafted have no person to name as their author: they go.
    op.execute("DELETE FROM content_translation WHERE author_execution_id IS NOT NULL")
    op.drop_constraint(
        "fk_content_translation_author_execution", "content_translation", type_="foreignkey"
    )
    op.drop_constraint(
        op.f("ck_content_translation_one_author"), "content_translation", type_="check"
    )
    op.alter_column("content_translation", "author_user_id", nullable=False)
    op.drop_column("content_translation", "author_execution_id")
