"""First Hello: instant replies to comments

``first_hello_setting``: whether a brand has First Hello on for a kind of message (off until a
person turns it on; only ``comments`` for now). ``first_hello_answer``: what First Hello did
with one comment the community manager sorted for it: its reply asked of the Action Gateway,
a suggestion kept for a person, or handed to a person and why.

``community_triage.auto``: the sorting was started by First Hello when comments came in, not
by a person. Expand only: existing rows are false.

Revision ID: 0445
Revises: 0426
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0445"
down_revision = "0426"
branch_labels = None
depends_on = None


def _stamps() -> list[sa.Column[sa.DateTime]]:
    return [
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
    ]


def upgrade() -> None:
    op.add_column(
        "community_triage",
        sa.Column("auto", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_table(
        "first_hello_setting",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint("kind IN ('comments')", name=op.f("ck_first_hello_setting_kind_valid")),
        sa.ForeignKeyConstraint(
            ["changed_by"],
            ["app_user.id"],
            name=op.f("fk_first_hello_setting_changed_by_app_user"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_first_hello_setting_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_first_hello_setting")),
        sa.UniqueConstraint("brand_id", "kind", name=op.f("uq_first_hello_setting_brand_id")),
    )
    op.create_index(
        op.f("ix_first_hello_setting_organization_id"),
        "first_hello_setting",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "first_hello_answer",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("comment_id", sa.Uuid(), nullable=False),
        sa.Column("triage_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.String(length=10), nullable=False),
        sa.Column("answer", sa.String(length=10000), nullable=True),
        sa.Column("handoff_code", sa.String(length=20), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("agent_ref", sa.String(length=80), nullable=False),
        sa.Column("reply_id", sa.Uuid(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint(
            "(status = 'handed_off') = (handoff_code IS NOT NULL) AND (handoff_code IS NULL "
            "OR handoff_code IN ('escalated', 'complaint', 'not_confident', 'needs_check', "
            "'always_human', 'not_sent'))",
            name=op.f("ck_first_hello_answer_handoff_says_why"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_first_hello_answer_realm_valid"),
        ),
        sa.CheckConstraint(
            "status <> 'replied' OR reply_id IS NOT NULL",
            name=op.f("ck_first_hello_answer_replied_has_reply"),
        ),
        sa.CheckConstraint(
            "status = 'replied' OR reason IS NOT NULL",
            name=op.f("ck_first_hello_answer_says_why"),
        ),
        sa.CheckConstraint(
            "status IN ('replied', 'suggested', 'handed_off', 'skipped')",
            name=op.f("ck_first_hello_answer_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "comment_id"],
            [
                "community_comment.organization_id",
                "community_comment.brand_id",
                "community_comment.id",
            ],
            name=op.f(
                "fk_first_hello_answer_organization_id_brand_id_comment_id_community_comment"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "triage_id"],
            [
                "community_triage.organization_id",
                "community_triage.brand_id",
                "community_triage.id",
            ],
            name=op.f("fk_first_hello_answer_organization_id_brand_id_triage_id_community_triage"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_first_hello_answer_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reply_id"],
            ["community_reply.id"],
            name=op.f("fk_first_hello_answer_reply_id_community_reply"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_first_hello_answer")),
        sa.UniqueConstraint("comment_id", name=op.f("uq_first_hello_answer_comment_id")),
    )
    op.create_index(
        "ix_first_hello_answer_brand_time",
        "first_hello_answer",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_first_hello_answer_organization_id"),
        "first_hello_answer",
        ["organization_id"],
        unique=False,
    )
    for table in ("first_hello_setting", "first_hello_answer"):
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_first_hello_answer_organization_id"), table_name="first_hello_answer")
    op.drop_index("ix_first_hello_answer_brand_time", table_name="first_hello_answer")
    op.drop_table("first_hello_answer")
    op.drop_index(op.f("ix_first_hello_setting_organization_id"), table_name="first_hello_setting")
    op.drop_table("first_hello_setting")
    op.drop_column("community_triage", "auto")
