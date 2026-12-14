"""master content

``master_content`` (backlog 4.1.2): versions of the channel-neutral content for an approved
brief (concept, headline, core message, body, claim ids, CTA, audience), each naming its
author: a person or an agent run (composite FK to ``agent_execution``). One version open
and one approved per brief. A trigger keeps every version's content fixed, and decided and
superseded versions fixed altogether (an approved one may only become superseded). Never
deleted by the app.

Revision ID: 0055
Revises: 0054
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "master_content",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("brief_id", sa.Uuid(), nullable=False),
        sa.Column("calendar_entry_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("concept", sa.String(length=2000), nullable=False),
        sa.Column("headline", sa.String(length=200), nullable=False),
        sa.Column("core_message", sa.String(length=1000), nullable=False),
        sa.Column("body", sa.String(length=20000), nullable=False),
        sa.Column("claim_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("cta", sa.String(length=200), nullable=True),
        sa.Column("audience_segment_id", sa.Uuid(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("based_on_id", sa.Uuid(), nullable=True),
        sa.Column("author_type", sa.String(length=10), nullable=False),
        sa.Column("author_user_id", sa.Uuid(), nullable=True),
        sa.Column("agent_execution_id", sa.Uuid(), nullable=True),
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
            "(author_type = 'user') = (author_user_id IS NOT NULL) AND (author_type = 'agent') = (agent_execution_id IS NOT NULL)",
            name=op.f("ck_master_content_names_its_author"),
        ),
        sa.CheckConstraint(
            "(status = 'superseded') = (superseded_at IS NOT NULL)",
            name=op.f("ck_master_content_superseded_has_time"),
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_at IS NOT NULL) OR status = 'superseded'",
            name=op.f("ck_master_content_decided_has_time"),
        ),
        sa.CheckConstraint(
            "author_type IN ('user', 'agent')", name=op.f("ck_master_content_author_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_master_content_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'rejected' OR decision_note IS NOT NULL",
            name=op.f("ck_master_content_rejected_says_why"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'in_qa', 'approved', 'rejected', 'superseded')",
            name=op.f("ck_master_content_status_valid"),
        ),
        sa.CheckConstraint(
            "cardinality(claim_ids) <= 20", name=op.f("ck_master_content_claims_limited")
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_master_content_version_positive")),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_master_content_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "based_on_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
            name=op.f("fk_master_content_organization_id_brand_id_based_on_id_master_content"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
            name=op.f("fk_master_content_organization_id_brand_id_brief_id_content_brief"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_master_content_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_master_content")),
        sa.UniqueConstraint("brief_id", "version", name=op.f("uq_master_content_brief_id_version")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_master_content_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_master_content_brand", "master_content", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_master_content_organization_id"),
        "master_content",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_master_content_approved",
        "master_content",
        ["brief_id"],
        unique=True,
        postgresql_where="status = 'approved'",
    )
    op.create_index(
        "uq_master_content_open",
        "master_content",
        ["brief_id"],
        unique=True,
        postgresql_where="status IN ('draft', 'in_qa')",
    )
    enable_tenant_rls("master_content")
    grant_purge("master_content")
    grant_dml("master_content", delete=False)
    op.execute(
        """
        CREATE FUNCTION mos_master_content_fixed() RETURNS trigger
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
            IF (to_jsonb(NEW) - reviewing) IS DISTINCT FROM (to_jsonb(OLD) - reviewing) THEN
                RAISE EXCEPTION 'master content versions are never edited; write a new version'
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
                RAISE EXCEPTION 'a decided master content version cannot be changed'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER master_content_fixed BEFORE UPDATE ON master_content "
        "FOR EACH ROW EXECUTE FUNCTION mos_master_content_fixed()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER master_content_fixed ON master_content")
    op.execute("DROP FUNCTION mos_master_content_fixed()")
    op.drop_index(
        "uq_master_content_open",
        table_name="master_content",
        postgresql_where="status IN ('draft', 'in_qa')",
    )
    op.drop_index(
        "uq_master_content_approved",
        table_name="master_content",
        postgresql_where="status = 'approved'",
    )
    op.drop_index(op.f("ix_master_content_organization_id"), table_name="master_content")
    op.drop_index("ix_master_content_brand", table_name="master_content")
    op.drop_table("master_content")
