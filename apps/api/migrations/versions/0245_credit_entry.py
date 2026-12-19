"""credit ledger

``credit_entry`` (backlog 9.2.4, OD-03): an organization's credits, append-only. Grants add
credits that may expire; spends take them from one grant each. The app reads and inserts;
the platform role inserts grants for an organization (packs and adjustments by an operator
until payments exist). Tenant RLS; the purge role may delete.

Revision ID: 0245
Revises: 0150
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0245"
down_revision = "0150"
branch_labels = None
depends_on = None

PLATFORM_ROLE = "mos_platform"


def upgrade() -> None:
    op.create_table(
        "credit_entry",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("credits", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=12), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("action", sa.String(length=40), nullable=True),
        sa.Column("grant_id", sa.Uuid(), nullable=True),
        sa.Column("price_list_version", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_by", sa.String(length=320), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("kind IN ('grant', 'spend')", name=op.f("ck_credit_entry_kind_known")),
        sa.CheckConstraint("credits >= 1", name=op.f("ck_credit_entry_credits_positive")),
        sa.CheckConstraint(
            "(kind = 'grant') = (grant_id IS NULL) AND (kind = 'grant') = (source IS NOT NULL) "
            "AND (kind = 'spend') = (action IS NOT NULL)",
            name=op.f("ck_credit_entry_kind_shape"),
        ),
        sa.CheckConstraint(
            "source IS NULL OR source IN ('plan', 'pack', 'trial', 'adjustment')",
            name=op.f("ck_credit_entry_source_known"),
        ),
        sa.CheckConstraint(
            "kind = 'grant' OR expires_at IS NULL",
            name=op.f("ck_credit_entry_only_grants_expire"),
        ),
        sa.ForeignKeyConstraint(
            ["grant_id"], ["credit_entry.id"], name=op.f("fk_credit_entry_grant_id_credit_entry")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credit_entry")),
    )
    op.create_index(op.f("ix_credit_entry_organization_id"), "credit_entry", ["organization_id"])
    op.create_index(
        "uq_credit_entry_grant_key",
        "credit_entry",
        ["organization_id", "key"],
        unique=True,
        postgresql_where=sa.text("kind = 'grant'"),
    )
    op.create_index(
        "uq_credit_entry_spend_key",
        "credit_entry",
        ["organization_id", "key", "grant_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'spend'"),
    )
    enable_tenant_rls("credit_entry")
    grant_dml("credit_entry", append_only=True)
    grant_purge("credit_entry")
    op.execute(f"GRANT SELECT, INSERT ON credit_entry TO {PLATFORM_ROLE}")


def downgrade() -> None:
    op.drop_table("credit_entry")
