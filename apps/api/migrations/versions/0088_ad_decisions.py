"""ad decisions run

``ad_decision`` (backlog 7.4.3) keeps how a change to a running campaign goes through the
Action Gateway and the connector worker: who asked for it and when, the gateway requests
asked and the attempts made, why it stopped, and when it ran. One change is in flight per
campaign at a time (a partial unique index). Expand only.

Revision ID: 0088
Revises: 0087
"""

import sqlalchemy as sa
from alembic import op

revision = "0088"
down_revision = "0087"
branch_labels = None
depends_on = None

ATTEMPTS = "attempts >= 0 AND requests >= 0 AND attempts <= requests * 5"


def upgrade() -> None:
    op.add_column("ad_decision", sa.Column("requested_by", sa.Uuid(), nullable=True))
    op.add_column(
        "ad_decision", sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "ad_decision",
        sa.Column("requests", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "ad_decision",
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("ad_decision", sa.Column("reason", sa.String(length=1000), nullable=True))
    op.add_column(
        "ad_decision", sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_ad_decision_requested_by_app_user"),
        "ad_decision",
        "app_user",
        ["requested_by"],
        ["id"],
    )
    op.create_check_constraint(op.f("ck_ad_decision_attempts_range"), "ad_decision", ATTEMPTS)
    op.create_index(
        "uq_ad_decision_in_flight",
        "ad_decision",
        ["ad_campaign_id"],
        unique=True,
        postgresql_where=sa.text("status = 'requested' AND kind <> 'launch'"),
    )


def downgrade() -> None:
    op.drop_index("uq_ad_decision_in_flight", table_name="ad_decision")
    op.drop_constraint(op.f("ck_ad_decision_attempts_range"), "ad_decision", type_="check")
    op.drop_constraint(
        op.f("fk_ad_decision_requested_by_app_user"), "ad_decision", type_="foreignkey"
    )
    for column in (
        "executed_at",
        "reason",
        "attempts",
        "requests",
        "requested_at",
        "requested_by",
    ):
        op.drop_column("ad_decision", column)
