"""publication change

``publication_change`` (backlog 5.3.3): a person's request to edit or delete a post that
was published by API, sent as ``content.edit_published`` or ``content.delete`` through the
Action Gateway as that person, with its attempts and the time the platform's read showed
the change. An edit names the newer approved adaptation version whose copy it sends. One
open change per post. Never deleted by the app.

Revision ID: 0067
Revises: 0066
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "publication_change",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=30), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("adaptation_id", sa.Uuid(), nullable=True),
        sa.Column("copy", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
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
            "(kind = 'edit') = (adaptation_id IS NOT NULL AND copy IS NOT NULL)",
            name=op.f("ck_publication_change_edit_has_version"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_publication_change_realm_valid")
        ),
        sa.CheckConstraint(
            "kind IN ('edit', 'delete')", name=op.f("ck_publication_change_kind_valid")
        ),
        sa.CheckConstraint(
            "status <> 'done' OR verified_at IS NOT NULL",
            name=op.f("ck_publication_change_done_is_verified"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'awaiting_approval', 'unknown', 'done', 'failed')",
            name=op.f("ck_publication_change_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL",
            name=op.f("ck_publication_change_says_why"),
        ),
        sa.CheckConstraint(
            "attempts BETWEEN 0 AND 5", name=op.f("ck_publication_change_attempts_range")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_publication_change_organization_id_action_request_id_action_request"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name=op.f(
                "fk_publication_change_organization_id_brand_id_adaptation_id_channel_adaptation"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_publication_change_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
            name=op.f("fk_publication_change_organization_id_brand_id_publication_id_publication"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_publication_change_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["app_user.id"],
            name=op.f("fk_publication_change_requested_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publication_change")),
        sa.UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name=op.f("uq_publication_change_organization_id_idempotency_key"),
        ),
    )
    op.create_index(
        op.f("ix_publication_change_organization_id"),
        "publication_change",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_publication_change_publication",
        "publication_change",
        ["publication_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_publication_change_open",
        "publication_change",
        ["publication_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'awaiting_approval', 'unknown')"),
    )
    enable_tenant_rls("publication_change")
    grant_purge("publication_change")
    grant_dml("publication_change", delete=False)


def downgrade() -> None:
    op.drop_index(
        "uq_publication_change_open",
        table_name="publication_change",
        postgresql_where=sa.text("status IN ('queued', 'awaiting_approval', 'unknown')"),
    )
    op.drop_index("ix_publication_change_publication", table_name="publication_change")
    op.drop_index(op.f("ix_publication_change_organization_id"), table_name="publication_change")
    op.drop_table("publication_change")
