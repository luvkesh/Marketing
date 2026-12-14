"""publications

``publication`` (backlog 5.3.1): an approved channel adaptation scheduled to one of the
brand's accounts, or to be posted by a person (assisted mode), with the content as approved,
its attempts, and the platform's id and link once its own read verified the post. One live
publication per adaptation and account (partial unique index, NULLs not distinct, so one
assisted publication per adaptation too). ``integration_account`` gains a unique
``(organization_id, brand_id, id)`` as the target of its brand-scoped reference. Never
deleted by the app.

Revision ID: 0062
Revises: 0061
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        op.f("uq_integration_account_organization_id_brand_id_id"),
        "integration_account",
        ["organization_id", "brand_id", "id"],
    )
    op.create_table(
        "publication",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("adaptation_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=True),
        sa.Column("channel", sa.String(length=30), nullable=False),
        sa.Column("format", sa.String(length=30), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("mode_reason", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("external_id", sa.String(length=200), nullable=True),
        sa.Column("url", sa.String(length=1000), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=1000), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("scheduled_by", sa.Uuid(), nullable=False),
        sa.Column("posted_by", sa.Uuid(), nullable=True),
        sa.Column("cancelled_by", sa.Uuid(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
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
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
            name=op.f("ck_publication_cancelled_has_time"),
        ),
        sa.CheckConstraint(
            "CASE WHEN mode = 'assisted' THEN status IN ('awaiting_person', 'posted_by_person', 'cancelled', 'deleted') ELSE status NOT IN ('awaiting_person', 'posted_by_person') END",
            name=op.f("ck_publication_status_fits_mode"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_publication_realm_valid")
        ),
        sa.CheckConstraint(
            "mode = 'assisted' OR integration_account_id IS NOT NULL",
            name=op.f("ck_publication_api_has_account"),
        ),
        sa.CheckConstraint("mode IN ('api', 'assisted')", name=op.f("ck_publication_mode_valid")),
        sa.CheckConstraint(
            "status <> 'posted_by_person' OR url IS NOT NULL",
            name=op.f("ck_publication_posted_has_link"),
        ),
        sa.CheckConstraint(
            "status <> 'published' OR (external_id IS NOT NULL AND verified_at IS NOT NULL)",
            name=op.f("ck_publication_published_is_verified"),
        ),
        sa.CheckConstraint(
            "status IN ('awaiting_approval', 'scheduled', 'publishing', 'published', 'failed', 'unknown', 'held', 'cancelled', 'deleted', 'awaiting_person', 'posted_by_person')",
            name=op.f("ck_publication_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('held', 'failed', 'unknown') OR reason IS NOT NULL",
            name=op.f("ck_publication_says_why"),
        ),
        sa.CheckConstraint("attempts BETWEEN 0 AND 5", name=op.f("ck_publication_attempts_range")),
        sa.ForeignKeyConstraint(
            ["cancelled_by"], ["app_user.id"], name=op.f("fk_publication_cancelled_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_publication_organization_id_action_request_id_action_request"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name=op.f("fk_publication_organization_id_brand_id_adaptation_id_channel_adaptation"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_publication_organization_id_brand_id_integration_account_id_integration_account"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_publication_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["posted_by"], ["app_user.id"], name=op.f("fk_publication_posted_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["scheduled_by"], ["app_user.id"], name=op.f("fk_publication_scheduled_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_publication")),
        sa.UniqueConstraint(
            "organization_id",
            "idempotency_key",
            name=op.f("uq_publication_organization_id_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_publication_brand_time", "publication", ["brand_id", "scheduled_at"], unique=False
    )
    op.create_index(
        op.f("ix_publication_organization_id"), "publication", ["organization_id"], unique=False
    )
    op.create_index(
        "uq_publication_live",
        "publication",
        ["adaptation_id", "integration_account_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text(
            "status IN ('awaiting_approval', 'scheduled', 'publishing', 'unknown', 'held', 'awaiting_person', 'published', 'posted_by_person')"
        ),
    )
    enable_tenant_rls("publication")
    grant_purge("publication")
    grant_dml("publication", delete=False)


def downgrade() -> None:
    op.drop_index(
        "uq_publication_live",
        table_name="publication",
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text(
            "status IN ('awaiting_approval', 'scheduled', 'publishing', 'unknown', 'held', 'awaiting_person', 'published', 'posted_by_person')"
        ),
    )
    op.drop_index(op.f("ix_publication_organization_id"), table_name="publication")
    op.drop_index("ix_publication_brand_time", table_name="publication")
    op.drop_table("publication")
    op.drop_constraint(
        op.f("uq_integration_account_organization_id_brand_id_id"),
        "integration_account",
        type_="unique",
    )
