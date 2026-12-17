"""site link proposals

Internal links (backlog 6.10.1): ``site_link_proposal``, a link to a new page (published
and verified) proposed from another page of the same site, with the source page as the CMS
returned it, the anchor text found verbatim in its text and the terms the pages share. A
person makes one a site change draft or dismisses it; rows are never deleted.

Revision ID: 0098
Revises: 0097
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None

TABLE = "site_link_proposal"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("site_change_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("source_ref", sa.String(length=200), nullable=False),
        sa.Column("source_kind", sa.String(length=40), nullable=False),
        sa.Column("source_path", sa.String(length=2000), nullable=False),
        sa.Column("source_title", sa.String(length=300), nullable=False),
        sa.Column("source_version", sa.String(length=200), nullable=False),
        sa.Column("anchor_text", sa.String(length=200), nullable=False),
        sa.Column("context", sa.String(length=400), nullable=False),
        sa.Column("href", sa.String(length=2000), nullable=False),
        sa.Column("shared_terms", postgresql.ARRAY(sa.String(length=60)), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("asked_by", sa.Uuid(), nullable=True),
        sa.Column("change_id", sa.Uuid(), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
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
            "status IN ('proposed', 'drafted', 'dismissed', 'stale')",
            name=op.f("ck_site_link_proposal_status_valid"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_site_link_proposal_realm_valid")
        ),
        sa.CheckConstraint(
            "number >= 0 AND score >= 0", name=op.f("ck_site_link_proposal_counts_valid")
        ),
        sa.CheckConstraint(
            "(status = 'drafted') = (change_id IS NOT NULL)",
            name=op.f("ck_site_link_proposal_drafted_has_change"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('drafted', 'dismissed')"
            " OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name=op.f("ck_site_link_proposal_decided_has_person"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_site_link_proposal_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            name=op.f("fk_site_link_proposal_organization_id_brand_id_site_id_site"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
            name=op.f("fk_site_link_proposal_organization_id_brand_id_site_change_id_site_change"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "change_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
            name=op.f("fk_site_link_proposal_organization_id_brand_id_change_id_site_change"),
        ),
        sa.ForeignKeyConstraint(
            ["asked_by"], ["app_user.id"], name=op.f("fk_site_link_proposal_asked_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["app_user.id"],
            name=op.f("fk_site_link_proposal_decided_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_link_proposal")),
        sa.UniqueConstraint(
            "site_change_id", "number", name=op.f("uq_site_link_proposal_site_change_id_number")
        ),
    )
    op.create_index(op.f("ix_site_link_proposal_organization_id"), TABLE, ["organization_id"])
    op.create_index(
        "uq_site_link_proposal_open",
        TABLE,
        ["site_change_id", "source_path"],
        unique=True,
        postgresql_where=sa.text("status IN ('proposed', 'drafted')"),
    )
    enable_tenant_rls(TABLE)
    grant_purge(TABLE)
    grant_dml(TABLE, delete=False)


def downgrade() -> None:
    op.drop_table(TABLE)
