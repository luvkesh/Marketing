"""pauses that also pause the platform's campaigns

``pause_switch.pause_platform`` (backlog 7.8.1): a pause that also pauses every active paid
campaign in its scope on the ad platform. Each of those is an ``ads.pause`` asked by the
pause itself, so ``action_request.requester_type`` now also takes ``pause`` (its ref is
the pause's id). Expand only.

Revision ID: 0087
Revises: 0086
"""

import sqlalchemy as sa
from alembic import op

revision = "0087"
down_revision = "0086"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pause_switch",
        sa.Column("pause_platform", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.drop_constraint(op.f("ck_action_request_requester_valid"), "action_request", type_="check")
    op.create_check_constraint(
        op.f("ck_action_request_requester_valid"),
        "action_request",
        "requester_type IN ('user', 'agent', 'pause')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_action_request_requester_valid"), "action_request", type_="check")
    op.create_check_constraint(
        op.f("ck_action_request_requester_valid"),
        "action_request",
        "requester_type IN ('user', 'agent')",
    )
    op.drop_column("pause_switch", "pause_platform")
