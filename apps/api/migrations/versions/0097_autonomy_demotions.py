"""autonomy demotions

Automatic one-level demotion (backlog 8.4.2, AUTONOMY_POLICY.md §7): ``autonomy_setting``
may now be set by the system (``set_by_type`` ``system``, ``set_by`` NULL), and
``autonomy_demotion`` keeps one row per incident that demoted autonomy, unique per trigger.
Expand only: existing rows are people's settings (``set_by_type`` defaults to ``user``).
The downgrade removes the system's settings before ``set_by`` is required again; the
places they covered fall back to L1 (lower, never higher).

Revision ID: 0097
Revises: 0093
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0097"
down_revision = "0093"
branch_labels = None
depends_on = None

TRIGGERS = "'policy_incident', 'spend_discrepancy', 'negative_outcomes', 'integration_anomaly'"


def upgrade() -> None:
    op.add_column(
        "autonomy_setting",
        sa.Column("set_by_type", sa.String(length=10), server_default="user", nullable=False),
    )
    op.alter_column("autonomy_setting", "set_by", existing_type=sa.Uuid(), nullable=True)
    op.create_check_constraint(
        op.f("ck_autonomy_setting_set_by_type_valid"),
        "autonomy_setting",
        "set_by_type IN ('user', 'system')",
    )
    op.create_check_constraint(
        op.f("ck_autonomy_setting_set_by_given"),
        "autonomy_setting",
        "(set_by_type = 'user') = (set_by IS NOT NULL)",
    )

    op.create_table(
        "autonomy_demotion",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("trigger_kind", sa.String(length=30), nullable=False),
        sa.Column("trigger_ref", sa.String(length=200), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            f"trigger_kind IN ({TRIGGERS})", name=op.f("ck_autonomy_demotion_trigger_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(evidence) = 'array'", name=op.f("ck_autonomy_demotion_evidence_list")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(changes) = 'array'", name=op.f("ck_autonomy_demotion_changes_list")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_autonomy_demotion_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_autonomy_demotion")),
        sa.UniqueConstraint(
            "organization_id",
            "trigger_kind",
            "trigger_ref",
            name=op.f("uq_autonomy_demotion_organization_id_trigger_kind_trigger_ref"),
        ),
    )
    op.create_index(
        op.f("ix_autonomy_demotion_organization_id"), "autonomy_demotion", ["organization_id"]
    )
    op.create_index(
        "ix_autonomy_demotion_brand_created",
        "autonomy_demotion",
        ["organization_id", "brand_id", "created_at"],
    )
    enable_tenant_rls("autonomy_demotion")
    grant_purge("autonomy_demotion")
    grant_dml("autonomy_demotion", append_only=True)


def downgrade() -> None:
    op.drop_table("autonomy_demotion")
    # The system's settings go. What they superseded stays in the history and is not
    # brought back: those places fall to L1, which is lower, never higher.
    op.execute("DELETE FROM autonomy_setting WHERE set_by_type = 'system'")
    op.drop_constraint(op.f("ck_autonomy_setting_set_by_given"), "autonomy_setting", type_="check")
    op.drop_constraint(
        op.f("ck_autonomy_setting_set_by_type_valid"), "autonomy_setting", type_="check"
    )
    op.alter_column("autonomy_setting", "set_by", existing_type=sa.Uuid(), nullable=False)
    op.drop_column("autonomy_setting", "set_by_type")
