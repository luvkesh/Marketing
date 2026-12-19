"""the WhatsApp sales assistant

``sales_assistant_setting``: whether a brand has the WhatsApp sales assistant on (off until a
person turns it on). ``sales_assistant_answer``: what the assistant did with one customer
message, kept once per message: its answer, the catalog products it rests on, and whether it
was asked of the Action Gateway as a reply, kept as a draft, or handed to a person and why.

``community_reply.requested_by_agent``: set when the assistant asked for the reply, so the
gateway is asked in the agent's name. Expand only: existing replies keep NULL.

Revision ID: 0220
Revises: 0150
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0220"
down_revision = "0150"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_assistant_setting",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["changed_by"],
            ["app_user.id"],
            name=op.f("fk_sales_assistant_setting_changed_by_app_user"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_sales_assistant_setting_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_assistant_setting")),
        sa.UniqueConstraint("brand_id", name=op.f("uq_sales_assistant_setting_brand_id")),
    )
    op.create_index(
        op.f("ix_sales_assistant_setting_organization_id"),
        "sales_assistant_setting",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "sales_assistant_answer",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("comment_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("started_by", sa.Uuid(), nullable=False),
        sa.Column("answer", sa.String(length=10000), nullable=True),
        sa.Column("intent", sa.String(length=20), nullable=True),
        sa.Column("confidence", sa.String(length=10), nullable=True),
        sa.Column("product_refs", postgresql.ARRAY(sa.String(length=100)), nullable=False),
        sa.Column("handoff_code", sa.String(length=20), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("checks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("agent_ref", sa.String(length=80), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("reply_id", sa.Uuid(), nullable=True),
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
            "(status = 'handed_off') = (handoff_code IS NOT NULL) AND (handoff_code IS NULL OR handoff_code IN ('assistant_asked', 'intent', 'not_confident', 'always_human', 'no_product', 'invalid_answer'))",
            name=op.f("ck_sales_assistant_answer_handoff_says_why"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_sales_assistant_answer_realm_valid"),
        ),
        sa.CheckConstraint(
            "status <> 'replied' OR reply_id IS NOT NULL",
            name=op.f("ck_sales_assistant_answer_replied_has_reply"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'answering', 'replied', 'drafted', 'handed_off', 'skipped', 'failed')",
            name=op.f("ck_sales_assistant_answer_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('handed_off', 'skipped', 'failed') OR reason IS NOT NULL",
            name=op.f("ck_sales_assistant_answer_says_why"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('replied', 'drafted') OR answer IS NOT NULL",
            name=op.f("ck_sales_assistant_answer_answer_kept"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "comment_id"],
            [
                "community_comment.organization_id",
                "community_comment.brand_id",
                "community_comment.id",
            ],
            name=op.f(
                "fk_sales_assistant_answer_organization_id_brand_id_comment_id_community_comment"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_sales_assistant_answer_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reply_id"],
            ["community_reply.id"],
            name=op.f("fk_sales_assistant_answer_reply_id_community_reply"),
        ),
        sa.ForeignKeyConstraint(
            ["started_by"],
            ["app_user.id"],
            name=op.f("fk_sales_assistant_answer_started_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_assistant_answer")),
        sa.UniqueConstraint("comment_id", name=op.f("uq_sales_assistant_answer_comment_id")),
    )
    op.create_index(
        "ix_sales_assistant_answer_brand_time",
        "sales_assistant_answer",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_sales_assistant_answer_organization_id"),
        "sales_assistant_answer",
        ["organization_id"],
        unique=False,
    )
    op.add_column(
        "community_reply", sa.Column("requested_by_agent", sa.String(length=80), nullable=True)
    )
    for table in ("sales_assistant_setting", "sales_assistant_answer"):
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_column("community_reply", "requested_by_agent")
    op.drop_index(
        op.f("ix_sales_assistant_answer_organization_id"), table_name="sales_assistant_answer"
    )
    op.drop_index("ix_sales_assistant_answer_brand_time", table_name="sales_assistant_answer")
    op.drop_table("sales_assistant_answer")
    op.drop_index(
        op.f("ix_sales_assistant_setting_organization_id"), table_name="sales_assistant_setting"
    )
    op.drop_table("sales_assistant_setting")
