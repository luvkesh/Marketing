"""content briefs

``content_brief`` (backlog 4.1.1): versions of the brief for a calendar entry (objective,
KPI, channel and format from the entry; topic, audience, key messages, claim ids, CTA, due
date and notes). One version open and one approved per entry. A trigger keeps a version's
content fixed once it leaves draft, and approved, rejected and superseded versions fixed
altogether (an approved one may only become superseded). Never deleted by the app.

Revision ID: 0054
Revises: 0053
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "content_brief",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("calendar_entry_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("objective_id", sa.Uuid(), nullable=False),
        sa.Column("kpi_key", sa.String(length=60), nullable=False),
        sa.Column("channel", sa.String(length=30), nullable=False),
        sa.Column("format", sa.String(length=30), nullable=False),
        sa.Column("topic", sa.String(length=300), nullable=False),
        sa.Column("audience_segment_id", sa.Uuid(), nullable=True),
        sa.Column("key_messages", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("claim_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("cta", sa.String(length=200), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("based_on_id", sa.Uuid(), nullable=True),
        sa.Column("created_by_type", sa.String(length=10), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_by_id", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by_id", sa.Uuid(), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by_id", sa.Uuid(), nullable=True),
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
            "(status = 'superseded') = (superseded_at IS NOT NULL)",
            name=op.f("ck_content_brief_superseded_has_time"),
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'rejected', 'superseded')) = (decided_at IS NOT NULL)",
            name=op.f("ck_content_brief_decided_has_time"),
        ),
        sa.CheckConstraint(
            "created_by_type IN ('user', 'agent')", name=op.f("ck_content_brief_creator_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_content_brief_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'rejected' OR decision_note IS NOT NULL",
            name=op.f("ck_content_brief_rejected_says_why"),
        ),
        sa.CheckConstraint(
            "status IN ('draft') OR cardinality(key_messages) >= 1",
            name=op.f("ck_content_brief_reviewed_has_messages"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'in_review', 'approved', 'rejected', 'superseded')",
            name=op.f("ck_content_brief_status_valid"),
        ),
        sa.CheckConstraint(
            "cardinality(claim_ids) <= 20", name=op.f("ck_content_brief_claims_limited")
        ),
        sa.CheckConstraint(
            "cardinality(key_messages) <= 5", name=op.f("ck_content_brief_key_messages_limited")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_content_brief_version_positive")),
        sa.ForeignKeyConstraint(
            ["organization_id", "audience_segment_id"],
            ["audience_segment.organization_id", "audience_segment.id"],
            name=op.f("fk_content_brief_organization_id_audience_segment_id_audience_segment"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "based_on_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
            name=op.f("fk_content_brief_organization_id_brand_id_based_on_id_content_brief"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "calendar_entry_id"],
            ["calendar_entry.organization_id", "calendar_entry.brand_id", "calendar_entry.id"],
            name=op.f("fk_content_brief_organization_id_brand_id_calendar_entry_id_calendar_entry"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_content_brief_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "objective_id"],
            ["business_objective.organization_id", "business_objective.id"],
            name=op.f("fk_content_brief_organization_id_objective_id_business_objective"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_content_brief")),
        sa.UniqueConstraint(
            "calendar_entry_id", "version", name=op.f("uq_content_brief_calendar_entry_id_version")
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_content_brief_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_content_brief_brand", "content_brief", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_content_brief_organization_id"), "content_brief", ["organization_id"], unique=False
    )
    op.create_index(
        "uq_content_brief_approved",
        "content_brief",
        ["calendar_entry_id"],
        unique=True,
        postgresql_where="status = 'approved'",
    )
    op.create_index(
        "uq_content_brief_open",
        "content_brief",
        ["calendar_entry_id"],
        unique=True,
        postgresql_where="status IN ('draft', 'in_review')",
    )
    enable_tenant_rls("content_brief")
    grant_purge("content_brief")
    grant_dml("content_brief", delete=False)
    op.execute(
        """
        CREATE FUNCTION mos_content_brief_fixed() RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            reviewing CONSTANT text[] := ARRAY['status', 'submitted_at', 'submitted_by_id',
                'decided_at', 'decided_by_id', 'decision_note', 'superseded_at',
                'superseded_by_id', 'updated_at'];
            finishing CONSTANT text[] := ARRAY['status', 'superseded_at', 'superseded_by_id',
                'updated_at'];
        BEGIN
            IF OLD.status <> 'draft'
                AND (to_jsonb(NEW) - reviewing) IS DISTINCT FROM (to_jsonb(OLD) - reviewing)
            THEN
                RAISE EXCEPTION 'a brief is only edited while it is a draft'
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
                RAISE EXCEPTION 'a decided brief cannot be changed'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER content_brief_fixed BEFORE UPDATE ON content_brief "
        "FOR EACH ROW EXECUTE FUNCTION mos_content_brief_fixed()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER content_brief_fixed ON content_brief")
    op.execute("DROP FUNCTION mos_content_brief_fixed()")
    op.drop_index(
        "uq_content_brief_open",
        table_name="content_brief",
        postgresql_where="status IN ('draft', 'in_review')",
    )
    op.drop_index(
        "uq_content_brief_approved",
        table_name="content_brief",
        postgresql_where="status = 'approved'",
    )
    op.drop_index(op.f("ix_content_brief_organization_id"), table_name="content_brief")
    op.drop_index("ix_content_brief_brand", table_name="content_brief")
    op.drop_table("content_brief")
