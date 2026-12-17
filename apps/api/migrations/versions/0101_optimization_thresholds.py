"""optimization thresholds

The organization's own sufficiency thresholds for optimization (backlog 8.2.1,
AUTONOMY_POLICY.md §5): one row per organization, each value within the platform's bounds
(never below its minimums, which are §5's defaults). Expand only; an organization without
a row uses the platform minimums.

Revision ID: 0101
Revises: 0097
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0101"
down_revision = "0097"
branch_labels = None
depends_on = None

BOUNDS = {
    "min_impressions": (1_000, 10_000_000),
    "min_conversions": (30, 100_000),
    "min_clicks": (30, 1_000_000),
    "cooling_off_hours": (72, 720),
}


def upgrade() -> None:
    op.create_table(
        "optimization_threshold",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in BOUNDS),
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
        *(
            sa.CheckConstraint(
                f"{name} BETWEEN {low} AND {high}",
                name=op.f(f"ck_optimization_threshold_{name}_bounds"),
            )
            for name, (low, high) in BOUNDS.items()
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["app_user.id"],
            name=op.f("fk_optimization_threshold_updated_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_optimization_threshold")),
        sa.UniqueConstraint(
            "organization_id", name=op.f("uq_optimization_threshold_organization_id")
        ),
    )
    op.create_index(
        op.f("ix_optimization_threshold_organization_id"),
        "optimization_threshold",
        ["organization_id"],
    )
    enable_tenant_rls("optimization_threshold")
    grant_purge("optimization_threshold")
    grant_dml("optimization_threshold", delete=False)


def downgrade() -> None:
    op.drop_table("optimization_threshold")
