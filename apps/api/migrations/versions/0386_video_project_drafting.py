"""video project drafting

``drafting`` as a video project status: the AI director is writing the plan
(mos.creative.video_director). The status check is widened; going back puts the old check
on again as NOT VALID, so projects in the new status stay as they are (no data loss).

Revision ID: 0386
Revises: 0395
"""

from alembic import op

revision = "0386"
down_revision = "0395"
branch_labels = None
depends_on = None

_NAME = "ck_video_project_status_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(_NAME), "video_project", type_="check")
    op.create_check_constraint(
        op.f(_NAME),
        "video_project",
        "status IN ('draft', 'drafting', 'making', 'cutting', 'ready', 'failed')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f(_NAME), "video_project", type_="check")
    op.execute(
        f"ALTER TABLE video_project ADD CONSTRAINT {_NAME} CHECK "
        "(status IN ('draft', 'making', 'cutting', 'ready', 'failed')) NOT VALID"
    )
