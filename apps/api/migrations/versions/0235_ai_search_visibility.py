"""ai search visibility

``ai_search_profile``, ``ai_search_question``, ``ai_search_check`` and ``ai_search_answer``
(backlog "AI search visibility"): the questions customers ask AI assistants, each check and
whether each sampled answer named the business.

Revision ID: 0235
Revises: 0315
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0235"
down_revision = "0315"
branch_labels = None
depends_on = None

TABLES = ("ai_search_profile", "ai_search_question", "ai_search_check", "ai_search_answer")


def upgrade() -> None:
    op.create_table(
        "ai_search_check",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("checked_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("names", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("domains", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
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
            "(status = 'done') = (finished_at IS NOT NULL)",
            name=op.f("ck_ai_search_check_done_has_time"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_ai_search_check_realm_valid")
        ),
        sa.CheckConstraint(
            "status IN ('running', 'done')", name=op.f("ck_ai_search_check_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ai_search_check_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_ai_search_check_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_search_check")),
        sa.UniqueConstraint(
            "brand_id",
            "data_realm",
            "checked_on",
            name=op.f("uq_ai_search_check_brand_id_data_realm_checked_on"),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_ai_search_check_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_ai_search_check_brand", "ai_search_check", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_ai_search_check_organization_id"),
        "ai_search_check",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "ai_search_profile",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("names", postgresql.ARRAY(sa.String(length=120)), nullable=False),
        sa.Column("domains", postgresql.ARRAY(sa.String(length=253)), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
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
            "country ~ '^[A-Z][A-Z]$'", name=op.f("ck_ai_search_profile_country_iso")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ai_search_profile_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["app_user.id"], name=op.f("fk_ai_search_profile_updated_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_search_profile")),
        sa.UniqueConstraint("brand_id", name=op.f("uq_ai_search_profile_brand_id")),
    )
    op.create_index(
        op.f("ix_ai_search_profile_organization_id"),
        "ai_search_profile",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "ai_search_question",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.String(length=300), nullable=False),
        sa.Column("text_key", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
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
            "status IN ('active', 'paused')", name=op.f("ck_ai_search_question_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_ai_search_question_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ai_search_question_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_search_question")),
        sa.UniqueConstraint(
            "brand_id", "text_key", name=op.f("uq_ai_search_question_brand_id_text_key")
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_ai_search_question_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_ai_search_question_brand",
        "ai_search_question",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_search_question_organization_id"),
        "ai_search_question",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "ai_search_answer",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("check_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.String(length=300), nullable=False),
        sa.Column("provider", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("named", sa.Boolean(), nullable=True),
        sa.Column("named_as", sa.String(length=253), nullable=True),
        sa.Column("cited", sa.Boolean(), nullable=True),
        sa.Column("sources", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("competitors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("suggestions_html", sa.Text(), nullable=True),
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
            "(status = 'answered') = (named IS NOT NULL AND cited IS NOT NULL AND answer IS NOT NULL AND asked_at IS NOT NULL)",
            name=op.f("ck_ai_search_answer_answered_has_facts"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_ai_search_answer_realm_valid")
        ),
        sa.CheckConstraint(
            "provider IN ('chatgpt', 'gemini', 'perplexity')",
            name=op.f("ck_ai_search_answer_provider_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('waiting', 'answered', 'failed', 'unavailable')",
            name=op.f("ck_ai_search_answer_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('failed', 'unavailable') OR reason IS NOT NULL",
            name=op.f("ck_ai_search_answer_says_why"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "check_id"],
            ["ai_search_check.organization_id", "ai_search_check.brand_id", "ai_search_check.id"],
            name=op.f("fk_ai_search_answer_organization_id_brand_id_check_id_ai_search_check"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "question_id"],
            [
                "ai_search_question.organization_id",
                "ai_search_question.brand_id",
                "ai_search_question.id",
            ],
            name=op.f(
                "fk_ai_search_answer_organization_id_brand_id_question_id_ai_search_question"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_ai_search_answer_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_search_answer")),
        sa.UniqueConstraint(
            "check_id",
            "question_id",
            "provider",
            name=op.f("uq_ai_search_answer_check_id_question_id_provider"),
        ),
    )
    op.create_index(
        "ix_ai_search_answer_check", "ai_search_answer", ["check_id", "provider"], unique=False
    )
    op.create_index(
        op.f("ix_ai_search_answer_organization_id"),
        "ai_search_answer",
        ["organization_id"],
        unique=False,
    )
    for table in TABLES:
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_ai_search_answer_organization_id"), table_name="ai_search_answer")
    op.drop_index("ix_ai_search_answer_check", table_name="ai_search_answer")
    op.drop_table("ai_search_answer")
    op.drop_index(op.f("ix_ai_search_question_organization_id"), table_name="ai_search_question")
    op.drop_index("ix_ai_search_question_brand", table_name="ai_search_question")
    op.drop_table("ai_search_question")
    op.drop_index(op.f("ix_ai_search_profile_organization_id"), table_name="ai_search_profile")
    op.drop_table("ai_search_profile")
    op.drop_index(op.f("ix_ai_search_check_organization_id"), table_name="ai_search_check")
    op.drop_index("ix_ai_search_check_brand", table_name="ai_search_check")
    op.drop_table("ai_search_check")
