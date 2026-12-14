"""calendar change proposals

AI agents' changes to calendar entries (backlog 3.5.3). calendar_change_proposal keeps each
one with the entry version it was made on, the fields or status it changes, the reason, the
agent execution and the Action Gateway request that decided it, and what became of it:
applied by the agent, pending, accepted or rejected by a person, or refused by the gateway.
calendar_entry_revision gains proposal_id, so a revision names the proposal it carries out.
Proposals are never deleted by the app.

Revision ID: 0044
Revises: 0043
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "calendar_change_proposal",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("entry_id", sa.Uuid(), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column(
            "changes", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("target_status", sa.String(length=20), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=False),
        sa.Column("agent_ref", sa.String(length=80), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(kind = 'edit' AND changes IS NOT NULL AND target_status IS NULL) OR (kind = 'status' AND target_status IS NOT NULL AND changes IS NULL)",
            name=op.f("ck_calendar_change_proposal_kind_has_its_change"),
        ),
        sa.CheckConstraint(
            "(status IN ('accepted', 'rejected')) = (decided_by IS NOT NULL)",
            name=op.f("ck_calendar_change_proposal_decided_by_a_person"),
        ),
        sa.CheckConstraint(
            "kind IN ('edit', 'status')", name=op.f("ck_calendar_change_proposal_kind_valid")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'applied', 'accepted', 'rejected', 'refused')",
            name=op.f("ck_calendar_change_proposal_status_valid"),
        ),
        sa.CheckConstraint(
            "(decided_by IS NULL) = (decided_at IS NULL)",
            name=op.f("ck_calendar_change_proposal_decided_at_set"),
        ),
        sa.CheckConstraint(
            "base_version >= 1", name=op.f("ck_calendar_change_proposal_base_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["app_user.id"],
            name=op.f("fk_calendar_change_proposal_decided_by_app_user"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f(
                "fk_calendar_change_proposal_organization_id_action_request_id_action_request"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f(
                "fk_calendar_change_proposal_organization_id_agent_execution_id_agent_execution"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
            name=op.f(
                "fk_calendar_change_proposal_organization_id_brand_id_entry_id_calendar_entry"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_calendar_change_proposal_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_calendar_change_proposal")),
        sa.UniqueConstraint(
            "action_request_id", name=op.f("uq_calendar_change_proposal_action_request_id")
        ),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_calendar_change_proposal_organization_id_id")
        ),
    )
    op.create_index(
        "ix_calendar_change_proposal_brand_status",
        "calendar_change_proposal",
        ["brand_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_calendar_change_proposal_entry", "calendar_change_proposal", ["entry_id"], unique=False
    )
    op.create_index(
        op.f("ix_calendar_change_proposal_organization_id"),
        "calendar_change_proposal",
        ["organization_id"],
        unique=False,
    )
    op.add_column("calendar_entry_revision", sa.Column("proposal_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_calendar_entry_revision_organization_id_proposal_id_calendar_change_proposal"),
        "calendar_entry_revision",
        "calendar_change_proposal",
        ["organization_id", "proposal_id"],
        ["organization_id", "id"],
    )
    enable_tenant_rls("calendar_change_proposal")
    grant_purge("calendar_change_proposal")
    grant_dml("calendar_change_proposal", delete=False)


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_calendar_entry_revision_organization_id_proposal_id_calendar_change_proposal"),
        "calendar_entry_revision",
        type_="foreignkey",
    )
    op.drop_column("calendar_entry_revision", "proposal_id")
    op.drop_index(
        op.f("ix_calendar_change_proposal_organization_id"), table_name="calendar_change_proposal"
    )
    op.drop_index("ix_calendar_change_proposal_entry", table_name="calendar_change_proposal")
    op.drop_index("ix_calendar_change_proposal_brand_status", table_name="calendar_change_proposal")
    op.drop_table("calendar_change_proposal")
