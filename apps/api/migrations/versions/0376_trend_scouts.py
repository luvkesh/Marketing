"""trend scouts

The trend scout names the big events and viral trends ahead that a brand could post about
(launches, award nights, big films, sporting events, viral formats), for the world and the
brand's countries, from its own knowledge with no source mapped. ``trend_scout`` keeps each
run and its items, which the Studio shows as the AI team's suggestions to check. At most one
run per brand is waiting or scouting at a time.

Revision ID: 0376
Revises: 0375
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0376"
down_revision = "0375"
branch_labels = None
depends_on = None

OPEN = "status IN ('requested', 'scouting')"


def upgrade() -> None:
    op.create_table(
        "trend_scout",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
        sa.Column("summary", sa.String(length=1000), nullable=True),
        sa.Column("knowledge_note", sa.String(length=500), nullable=True),
        sa.Column("items", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=True),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_trend_scout_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL",
            name=op.f("ck_trend_scout_failed_has_reason"),
        ),
        sa.CheckConstraint(
            "status <> 'found' OR agent_execution_id IS NOT NULL",
            name=op.f("ck_trend_scout_found_has_run"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'scouting', 'found', 'failed')",
            name=op.f("ck_trend_scout_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_trend_scout_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_trend_scout_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f("fk_trend_scout_organization_id_workflow_instance_id_workflow_instance"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_trend_scout_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trend_scout")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_trend_scout_organization_id_brand_id_id"),
        ),
    )
    op.create_index("ix_trend_scout_brand", "trend_scout", ["brand_id", "created_at"])
    op.create_index(op.f("ix_trend_scout_organization_id"), "trend_scout", ["organization_id"])
    op.create_index(
        "uq_trend_scout_open",
        "trend_scout",
        ["organization_id", "brand_id"],
        unique=True,
        postgresql_where=sa.text(OPEN),
    )
    enable_tenant_rls("trend_scout")
    grant_purge("trend_scout")
    # A run moves on (requested → scouting → found, or failed) and is never deleted.
    grant_dml("trend_scout", delete=False)


def downgrade() -> None:
    # The Studio then shows only what the app's own sources caught.
    op.drop_index("uq_trend_scout_open", table_name="trend_scout", postgresql_where=sa.text(OPEN))
    op.drop_index(op.f("ix_trend_scout_organization_id"), table_name="trend_scout")
    op.drop_index("ix_trend_scout_brand", table_name="trend_scout")
    op.drop_table("trend_scout")
