"""academy progress: the Academy lessons and explainer videos a person has finished

``academy_progress``: one row per person, organization and item (a lesson id from
``mos/academy/course.yaml`` or ``video:<id>`` for an explainer video).

Revision ID: 0370
Revises: 0340
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0370"
down_revision = "0340"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "academy_progress",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("item", sa.String(length=120), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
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
            ["user_id"],
            ["app_user.id"],
            name=op.f("fk_academy_progress_user_id_app_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academy_progress")),
        sa.UniqueConstraint(
            "organization_id",
            "user_id",
            "item",
            name=op.f("uq_academy_progress_organization_id_user_id_item"),
        ),
    )
    op.create_index(
        op.f("ix_academy_progress_organization_id"),
        "academy_progress",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("academy_progress")
    grant_purge("academy_progress")
    grant_dml("academy_progress")


def downgrade() -> None:
    op.drop_index(op.f("ix_academy_progress_organization_id"), table_name="academy_progress")
    op.drop_table("academy_progress")
