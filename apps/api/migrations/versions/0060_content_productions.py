"""content productions

``content_production`` (backlog 4.1.4): one run of the content production workflow for an
approved brief, with its status, the cycles of writing, checks and AI review so far, the
newest version the copywriter wrote and why it escalated or failed. One open per brief
(partial unique index). Never deleted by the app.

Revision ID: 0060
Revises: 0059
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_production",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("brief_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(), nullable=True),
        sa.Column("cycles", sa.Integer(), nullable=False),
        sa.Column("master_content_id", sa.Uuid(), nullable=True),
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
            name=op.f("ck_content_production_finished_when_closed"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_content_production_realm_valid")
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'writing', 'reviewing', 'ready', 'escalated', 'failed')",
            name=op.f("ck_content_production_status_valid"),
        ),
        sa.CheckConstraint(
            "cycles BETWEEN 0 AND 3", name=op.f("ck_content_production_cycles_range")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
            name=op.f("fk_content_production_organization_id_brand_id_brief_id_content_brief"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "master_content_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
            name=op.f(
                "fk_content_production_organization_id_brand_id_master_content_id_master_content"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_content_production_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "workflow_instance_id"],
            ["workflow_instance.organization_id", "workflow_instance.id"],
            name=op.f(
                "fk_content_production_organization_id_workflow_instance_id_workflow_instance"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_content_production_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_content_production")),
    )
    op.create_index(
        "ix_content_production_brand",
        "content_production",
        ["brand_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_content_production_organization_id"),
        "content_production",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_content_production_open",
        "content_production",
        ["brief_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('requested', 'writing', 'reviewing')"),
    )
    enable_tenant_rls("content_production")
    grant_purge("content_production")
    grant_dml("content_production", delete=False)


def downgrade() -> None:
    op.drop_index(
        "uq_content_production_open",
        table_name="content_production",
        postgresql_where=sa.text("status IN ('requested', 'writing', 'reviewing')"),
    )
    op.drop_index(op.f("ix_content_production_organization_id"), table_name="content_production")
    op.drop_index("ix_content_production_brand", table_name="content_production")
    op.drop_table("content_production")
