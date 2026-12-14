"""site change

``site_change`` (backlog 6.1.2): a versioned draft of one page of a site, an update of a
page the CMS has (with the page as it was when drafted, its version marker and a hash) or a
new page, with the newest run of its checks (6.1.3) and a person's decision (never its
writer). Its text never changes once written (trigger ``site_change_fixed``): a newer draft
for the same page supersedes it, and a decided one only moves from approved to superseded.
One open change per page of a site. Never deleted by the app.

Revision ID: 0069
Revises: 0068
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

FIXED = """
CREATE FUNCTION mos_site_change_fixed() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    reviewing CONSTANT text[] := ARRAY['status', 'qa', 'submitted_at', 'decided_by',
        'decided_at', 'decision_note', 'superseded_by_id', 'superseded_at', 'updated_at'];
    finishing CONSTANT text[] := ARRAY['status', 'superseded_by_id', 'superseded_at',
        'updated_at'];
BEGIN
    IF (to_jsonb(NEW) - reviewing) IS DISTINCT FROM (to_jsonb(OLD) - reviewing) THEN
        RAISE EXCEPTION 'site changes are never edited; write a newer draft'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status IN ('approved', 'rejected', 'superseded') AND (
        (to_jsonb(NEW) - finishing) IS DISTINCT FROM (to_jsonb(OLD) - finishing)
        OR NOT (
            NEW.status = OLD.status
                AND NEW.superseded_at IS NOT DISTINCT FROM OLD.superseded_at
                AND NEW.superseded_by_id IS NOT DISTINCT FROM OLD.superseded_by_id
            OR OLD.status = 'approved' AND NEW.status = 'superseded'
        )
    ) THEN
        RAISE EXCEPTION 'a decided site change cannot be changed'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "site_change",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("page_kind", sa.String(length=40), nullable=False),
        sa.Column("page_ref", sa.String(length=200), nullable=True),
        sa.Column("path", sa.String(length=2000), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=True),
        sa.Column("fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("claim_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("before_version", sa.String(length=200), nullable=True),
        sa.Column("before_hash", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("qa", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.String(length=1000), nullable=True),
        sa.Column("superseded_by_id", sa.Uuid(), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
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
            "(kind = 'update') = (page_ref IS NOT NULL AND before IS NOT NULL AND before_version IS NOT NULL AND before_hash IS NOT NULL) AND (kind = 'new') = (slug IS NOT NULL)",
            name=op.f("ck_site_change_kind_has_its_page"),
        ),
        sa.CheckConstraint(
            "(status = 'superseded') = (superseded_by_id IS NOT NULL)",
            name=op.f("ck_site_change_superseded_names_newer"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_site_change_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(fields) = 'object'", name=op.f("ck_site_change_fields_object")
        ),
        sa.CheckConstraint("kind IN ('update', 'new')", name=op.f("ck_site_change_kind_valid")),
        sa.CheckConstraint(
            "status IN ('draft', 'in_review', 'approved', 'rejected', 'superseded')",
            name=op.f("ck_site_change_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('approved', 'rejected') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name=op.f("ck_site_change_decided_has_person"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('in_review', 'approved', 'rejected') OR qa IS NOT NULL",
            name=op.f("ck_site_change_reviewed_has_checks"),
        ),
        sa.CheckConstraint(
            "cardinality(claim_ids) <= 20", name=op.f("ck_site_change_claims_limited")
        ),
        sa.CheckConstraint(
            "decided_by IS NULL OR decided_by <> created_by",
            name=op.f("ck_site_change_creator_not_reviewer"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_site_change_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["app_user.id"], name=op.f("fk_site_change_decided_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "site_id"],
            ["site.organization_id", "site.brand_id", "site.id"],
            name=op.f("fk_site_change_organization_id_brand_id_site_id_site"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "superseded_by_id"],
            ["site_change.organization_id", "site_change.brand_id", "site_change.id"],
            name=op.f("fk_site_change_organization_id_brand_id_superseded_by_id_site_change"),
            deferrable=True,
            initially="DEFERRED",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_site_change_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_change")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_site_change_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_site_change_organization_id"), "site_change", ["organization_id"], unique=False
    )
    op.create_index("ix_site_change_site", "site_change", ["site_id", "created_at"], unique=False)
    op.create_index(
        "uq_site_change_open",
        "site_change",
        ["site_id", "path"],
        unique=True,
        postgresql_where=sa.text("status IN ('draft', 'in_review', 'approved')"),
    )
    enable_tenant_rls("site_change")
    grant_purge("site_change")
    grant_dml("site_change", delete=False)
    op.execute(FIXED)
    op.execute(
        "CREATE TRIGGER site_change_fixed BEFORE UPDATE ON site_change "
        "FOR EACH ROW EXECUTE FUNCTION mos_site_change_fixed()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER site_change_fixed ON site_change")
    op.execute("DROP FUNCTION mos_site_change_fixed()")
    op.drop_index(
        "uq_site_change_open",
        table_name="site_change",
        postgresql_where=sa.text("status IN ('draft', 'in_review', 'approved')"),
    )
    op.drop_index("ix_site_change_site", table_name="site_change")
    op.drop_index(op.f("ix_site_change_organization_id"), table_name="site_change")
    op.drop_table("site_change")
