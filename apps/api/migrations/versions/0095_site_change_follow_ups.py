"""site change follow-ups

Found at once (backlog 6.9.4): ``site.indexnow_key``, the site's IndexNow key (public by
design: the site serves it at ``/<key>.txt``), and ``site_change_follow_up``, one row per
step after a new page was published and verified (its sitemap listing, its line in
llms.txt, each Search Console sitemap resubmission, the IndexNow notification) with its
outcome and reason. Rows are written once.

Revision ID: 0095
Revises: 0093
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0095"
down_revision = "0093"
branch_labels = None
depends_on = None

TABLE = "site_change_follow_up"


def upgrade() -> None:
    op.add_column("site", sa.Column("indexnow_key", sa.String(length=128), nullable=True))
    op.create_check_constraint(
        op.f("ck_site_indexnow_key_valid"), "site", "indexnow_key ~ '^[A-Za-z0-9-]{8,128}$'"
    )
    op.create_table(
        TABLE,
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_change_id", sa.Uuid(), nullable=False),
        sa.Column("step", sa.String(length=20), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=True),
        sa.Column("outcome", sa.String(length=10), nullable=False),
        sa.Column("detail", sa.String(length=1000), nullable=False),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "step IN ('sitemap', 'llms_txt', 'search_console', 'indexnow')",
            name=op.f("ck_site_change_follow_up_step_valid"),
        ),
        sa.CheckConstraint(
            "outcome IN ('done', 'failed', 'skipped', 'held')",
            name=op.f("ck_site_change_follow_up_outcome_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_site_change_follow_up_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
            name=op.f(
                "fk_site_change_follow_up_organization_id_brand_id_site_change_id_site_change"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_change_follow_up")),
    )
    op.create_index(op.f("ix_site_change_follow_up_organization_id"), TABLE, ["organization_id"])
    op.create_index(
        "uq_site_change_follow_up_step",
        TABLE,
        [
            "site_change_id",
            "step",
            sa.text("coalesce(integration_account_id, '00000000-0000-0000-0000-000000000000')"),
        ],
        unique=True,
    )
    enable_tenant_rls(TABLE)
    grant_purge(TABLE)
    grant_dml(TABLE, append_only=True)


def downgrade() -> None:
    op.drop_table(TABLE)
    op.drop_constraint(op.f("ck_site_indexnow_key_valid"), "site", type_="check")
    op.drop_column("site", "indexnow_key")
