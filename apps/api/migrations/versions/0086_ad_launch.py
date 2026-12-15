"""ad campaign launch

``ad_campaign`` (backlog 7.4.2) keeps how its launch goes: ``launch_state`` while it is
``launching`` (queued, awaiting an approval, or its outcome unknown), the gateway requests
asked and the attempts made through the connector worker, who asked to launch it and when, the reason it stopped, when the platform's campaign was
read back active (``launched_at``) and the end of its learning period. Expand only.

Revision ID: 0086
Revises: 0085
"""

import sqlalchemy as sa
from alembic import op

revision = "0086"
down_revision = "0085"
branch_labels = None
depends_on = None

CHECKS = {
    "launch_state_valid": (
        "launch_state IS NULL OR launch_state IN ('queued', 'awaiting_approval', 'unknown')"
    ),
    "launching_state": "(status = 'launching') = (launch_state IS NOT NULL)",
    "launched_complete": (
        "status NOT IN ('active', 'paused', 'ended') OR (platform_ref IS NOT NULL"
        " AND launched_at IS NOT NULL AND learning_until IS NOT NULL)"
    ),
    "attempts_range": "launch_attempts >= 0 AND launch_requests >= launch_attempts",
}


def upgrade() -> None:
    op.add_column("ad_campaign", sa.Column("launch_state", sa.String(length=20), nullable=True))
    op.add_column(
        "ad_campaign",
        sa.Column("launch_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "ad_campaign",
        sa.Column("launch_requests", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("ad_campaign", sa.Column("launch_requested_by", sa.Uuid(), nullable=True))
    op.add_column(
        "ad_campaign",
        sa.Column("launch_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("ad_campaign", sa.Column("reason", sa.String(length=1000), nullable=True))
    op.add_column(
        "ad_campaign", sa.Column("launched_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "ad_campaign", sa.Column("learning_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_ad_campaign_launch_requested_by_app_user"),
        "ad_campaign",
        "app_user",
        ["launch_requested_by"],
        ["id"],
    )
    for name, condition in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_ad_campaign_{name}"), "ad_campaign", condition)


def downgrade() -> None:
    for name in CHECKS:
        op.drop_constraint(op.f(f"ck_ad_campaign_{name}"), "ad_campaign", type_="check")
    op.drop_constraint(
        op.f("fk_ad_campaign_launch_requested_by_app_user"), "ad_campaign", type_="foreignkey"
    )
    for column in (
        "learning_until",
        "launched_at",
        "reason",
        "launch_requested_at",
        "launch_requested_by",
        "launch_requests",
        "launch_attempts",
        "launch_state",
    ):
        op.drop_column("ad_campaign", column)
