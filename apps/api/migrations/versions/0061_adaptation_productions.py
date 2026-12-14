"""adaptation productions

``adaptation_production`` (backlog 4.2.2): one run of the adaptation production workflow
for approved master content, with the formats asked for (``targets``: per format, the
asset versions shown, the newest adaptation written, its state and the problems found),
the cycles so far and why it escalated or failed. One open per master content version
(partial unique index). Never deleted by the app.

Revision ID: 0061
Revises: 0060
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "adaptation_production",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("master_content_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("cycles", sa.Integer(), nullable=False),
        sa.Column("targets", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            "(status IN ('ready', 'escalated', 'failed')) = (finished_at IS NOT NULL)",
            name=op.f("ck_adaptation_production_finished_when_closed"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')",
            name=op.f("ck_adaptation_production_realm_valid"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(targets) = 'array' AND jsonb_array_length(targets) BETWEEN 1 AND 10",
            name=op.f("ck_adaptation_production_targets_listed"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'writing', 'reviewing', 'ready', 'escalated', 'failed')",
            name=op.f("ck_adaptation_production_status_valid"),
        ),
        sa.CheckConstraint(
            "cycles BETWEEN 0 AND 3", name=op.f("ck_adaptation_production_cycles_range")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "master_content_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
            name=op.f(
                "fk_adaptation_production_organization_id_brand_id_master_content_id_master_content"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_adaptation_production_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f(
                "fk_adaptation_production_organization_id_workflow_instance_id_workflow_instance"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_adaptation_production_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_adaptation_production")),
    )
    op.create_index(
        "ix_adaptation_production_brand",
        "adaptation_production",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_adaptation_production_organization_id"),
        "adaptation_production",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_adaptation_production_open",
        "adaptation_production",
        ["master_content_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('requested', 'writing', 'reviewing')"),
    )
    enable_tenant_rls("adaptation_production")
    grant_purge("adaptation_production")
    grant_dml("adaptation_production", delete=False)


def downgrade() -> None:
    op.drop_index(
        "uq_adaptation_production_open",
        table_name="adaptation_production",
        postgresql_where=sa.text("status IN ('requested', 'writing', 'reviewing')"),
    )
    op.drop_index(
        op.f("ix_adaptation_production_organization_id"), table_name="adaptation_production"
    )
    op.drop_index("ix_adaptation_production_brand", table_name="adaptation_production")
    op.drop_table("adaptation_production")
