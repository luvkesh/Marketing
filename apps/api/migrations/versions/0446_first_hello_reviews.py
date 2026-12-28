"""First Hello on reviews: 4 and 5 star reviews answered at once

``community_triage.kind``: a sorting covers comments (every existing row) or, for First
Hello on reviews, reviews (``comment_ids`` then holds the reviews' ids).
``review_reply.requested_by_agent``: the agent that wrote a reply to a review, asked in its
own name. ``first_hello_setting.kind`` takes ``reviews``; ``first_hello_answer`` keeps what
First Hello did with a review (``review_id``, its ``review_reply_id``), so ``comment_id`` may be
empty when ``review_id`` is set: exactly one of them is.

Expand only. The downgrade removes what only this revision can have written (review
answers, review sortings) before it puts the old rules back.

Revision ID: 0446
Revises: 0455
"""

import sqlalchemy as sa
from alembic import op

revision = "0446"
down_revision = "0455"
branch_labels = None
depends_on = None

ANSWER = "first_hello_answer"


def upgrade() -> None:
    op.add_column(
        "community_triage",
        sa.Column(
            "kind", sa.String(length=10), server_default=sa.text("'comments'"), nullable=False
        ),
    )
    op.create_check_constraint(
        op.f("ck_community_triage_kind_valid"),
        "community_triage",
        "kind IN ('comments', 'reviews')",
    )
    op.add_column(
        "review_reply", sa.Column("requested_by_agent", sa.String(length=80), nullable=True)
    )
    op.drop_constraint(
        op.f("ck_first_hello_setting_kind_valid"), "first_hello_setting", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_first_hello_setting_kind_valid"),
        "first_hello_setting",
        "kind IN ('comments', 'reviews')",
    )
    op.add_column(ANSWER, sa.Column("review_id", sa.Uuid(), nullable=True))
    op.add_column(ANSWER, sa.Column("review_reply_id", sa.Uuid(), nullable=True))
    op.alter_column(ANSWER, "comment_id", existing_type=sa.Uuid(), nullable=True)
    op.create_foreign_key(
        op.f("fk_first_hello_answer_organization_id_brand_id_review_id_review"),
        ANSWER,
        "review",
        ["organization_id", "brand_id", "review_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_foreign_key(
        op.f("fk_first_hello_answer_review_reply_id_review_reply"),
        ANSWER,
        "review_reply",
        ["review_reply_id"],
        ["id"],
    )
    op.create_unique_constraint(op.f("uq_first_hello_answer_review_id"), ANSWER, ["review_id"])
    op.drop_constraint(op.f("ck_first_hello_answer_replied_has_reply"), ANSWER, type_="check")
    op.create_check_constraint(
        op.f("ck_first_hello_answer_replied_has_reply"),
        ANSWER,
        "status <> 'replied' OR reply_id IS NOT NULL OR review_reply_id IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_first_hello_answer_one_subject"),
        ANSWER,
        "(comment_id IS NULL) <> (review_id IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_first_hello_answer_reply_on_comment"),
        ANSWER,
        "reply_id IS NULL OR comment_id IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_first_hello_answer_review_reply_on_review"),
        ANSWER,
        "review_reply_id IS NULL OR review_id IS NOT NULL",
    )


def downgrade() -> None:
    op.execute(f"DELETE FROM {ANSWER} WHERE review_id IS NOT NULL")  # noqa: S608 (constant)
    op.execute("DELETE FROM community_triage WHERE kind = 'reviews'")
    op.execute("DELETE FROM first_hello_setting WHERE kind = 'reviews'")
    for name in ("review_reply_on_review", "reply_on_comment", "one_subject", "replied_has_reply"):
        op.drop_constraint(op.f(f"ck_first_hello_answer_{name}"), ANSWER, type_="check")
    op.create_check_constraint(
        op.f("ck_first_hello_answer_replied_has_reply"),
        ANSWER,
        "status <> 'replied' OR reply_id IS NOT NULL",
    )
    op.drop_constraint(op.f("uq_first_hello_answer_review_id"), ANSWER, type_="unique")
    op.drop_constraint(
        op.f("fk_first_hello_answer_review_reply_id_review_reply"), ANSWER, type_="foreignkey"
    )
    op.drop_constraint(
        op.f("fk_first_hello_answer_organization_id_brand_id_review_id_review"),
        ANSWER,
        type_="foreignkey",
    )
    op.alter_column(ANSWER, "comment_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_column(ANSWER, "review_reply_id")
    op.drop_column(ANSWER, "review_id")
    op.drop_constraint(
        op.f("ck_first_hello_setting_kind_valid"), "first_hello_setting", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_first_hello_setting_kind_valid"), "first_hello_setting", "kind IN ('comments')"
    )
    op.drop_column("review_reply", "requested_by_agent")
    op.drop_constraint(op.f("ck_community_triage_kind_valid"), "community_triage", type_="check")
    op.drop_column("community_triage", "kind")
