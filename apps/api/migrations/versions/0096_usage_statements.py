"""usage statements

``usage_statement`` (backlog 9.2.1): one closed calendar month (UTC) of an organization's
usage as ``usage_meter@1`` computed it from the ledgers, with each ledger's row count and id
digest and the sha256 of the canonical inputs. Append-only for the app (SELECT, INSERT).
Expand only.

Revision ID: 0096
Revises: 0093
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0096"
down_revision = "0093"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "usage_statement",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("meter", sa.String(length=40), nullable=False),
        sa.Column("figures", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ledgers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("inputs_sha256", sa.String(length=64), nullable=False),
        sa.Column("closed_by", sa.Uuid(), nullable=False),
        sa.Column(
            "closed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "extract(day FROM month) = 1", name=op.f("ck_usage_statement_month_first_day")
        ),
        sa.CheckConstraint(
            "inputs_sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_usage_statement_sha256_hex")
        ),
        sa.ForeignKeyConstraint(
            ["closed_by"], ["app_user.id"], name=op.f("fk_usage_statement_closed_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usage_statement")),
        sa.UniqueConstraint(
            "organization_id", "month", name=op.f("uq_usage_statement_organization_id_month")
        ),
    )
    op.create_index(
        op.f("ix_usage_statement_organization_id"), "usage_statement", ["organization_id"]
    )
    enable_tenant_rls("usage_statement")
    grant_purge("usage_statement")
    grant_dml("usage_statement", append_only=True)


def downgrade() -> None:
    op.drop_table("usage_statement")
