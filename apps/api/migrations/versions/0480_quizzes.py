"""quizzes that give a result and ask for a way to stay in touch (Quiz Hook)

``quiz``: a brand's short quiz (questions, results, what it asks for), drafted, live or
closed, with a version raised by every change once it has been live. ``quiz_response``: one
finished quiz with the answers given and the result shown, and, once the person left their
details, the contact made or found for them and the boxes they ticked.

Revision ID: 0480
Revises: 0461
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0480"
down_revision = "0461"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "quiz",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("intro", sa.String(500), nullable=True),
        sa.Column("questions", postgresql.JSONB(), nullable=False),
        sa.Column("outcomes", postgresql.JSONB(), nullable=False),
        sa.Column("asks_email", sa.Boolean(), nullable=False),
        sa.Column("asks_phone", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("data_realm", sa.String(10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('draft', 'live', 'closed')", name=op.f("ck_quiz_status_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_quiz_realm_valid")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_quiz_version_positive")),
        sa.CheckConstraint("asks_email OR asks_phone", name=op.f("ck_quiz_asks_an_address")),
        sa.CheckConstraint(
            "(status = 'draft') OR published_at IS NOT NULL",
            name=op.f("ck_quiz_published_has_time"),
        ),
        sa.CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL)", name=op.f("ck_quiz_closed_has_time")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_quiz_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_quiz_created_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quiz")),
        sa.UniqueConstraint(
            "organization_id", "brand_id", "id", name=op.f("uq_quiz_organization_id_brand_id_id")
        ),
    )
    op.create_index(op.f("ix_quiz_organization_id"), "quiz", ["organization_id"])
    op.create_index(
        "ix_quiz_brand", "quiz", ["organization_id", "brand_id", sa.text("created_at DESC")]
    )
    enable_tenant_rls("quiz")
    grant_purge("quiz")
    grant_dml("quiz", delete=False)

    op.create_table(
        "quiz_response",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("quiz_id", sa.Uuid(), nullable=False),
        sa.Column("quiz_version", sa.Integer(), nullable=False),
        sa.Column("answers", postgresql.JSONB(), nullable=False),
        sa.Column("outcome_key", sa.String(40), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("details_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_ok", sa.Boolean(), nullable=False),
        sa.Column("whatsapp_ok", sa.Boolean(), nullable=False),
        sa.Column("data_realm", sa.String(10), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_quiz_response_realm_valid")
        ),
        sa.CheckConstraint(
            "NOT (email_ok OR whatsapp_ok) OR details_at IS NOT NULL",
            name=op.f("ck_quiz_response_consent_with_details"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_quiz_response_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "quiz_id"],
            ["quiz.organization_id", "quiz.brand_id", "quiz.id"],
            name=op.f("fk_quiz_response_organization_id_brand_id_quiz_id_quiz"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
            name=op.f("fk_quiz_response_organization_id_brand_id_contact_id_contact"),
            ondelete="SET NULL (contact_id)",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quiz_response")),
    )
    op.create_index(op.f("ix_quiz_response_organization_id"), "quiz_response", ["organization_id"])
    op.create_index(
        "ix_quiz_response_quiz",
        "quiz_response",
        ["quiz_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index("ix_quiz_response_contact", "quiz_response", ["contact_id"])
    enable_tenant_rls("quiz_response")
    grant_purge("quiz_response")
    grant_dml("quiz_response", delete=False)


def downgrade() -> None:
    op.drop_table("quiz_response")
    op.drop_table("quiz")
