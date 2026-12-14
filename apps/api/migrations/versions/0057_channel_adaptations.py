"""channel adaptations

``channel_adaptation`` (backlog 4.2.2): versions of approved master content adapted to one
channel format, with the copy by field, the asset versions shown, the adaptation mode and
the author (a person or an agent run). One version open and one approved per brief and
format. A trigger keeps every version's content fixed, and decided and superseded versions
fixed altogether (an approved one may only become superseded). Never deleted by the app.
``qa_review`` gains the adaptation as a third subject.

Revision ID: 0057
Revises: 0056
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "channel_adaptation",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("master_content_id", sa.Uuid(), nullable=False),
        sa.Column("brief_id", sa.Uuid(), nullable=False),
        sa.Column("calendar_entry_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("format", sa.String(length=30), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("copy", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("asset_version_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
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
            name=op.f("ck_channel_adaptation_names_its_author"),
        ),
        sa.CheckConstraint(
            "(status = 'superseded') = (superseded_at IS NOT NULL)",
            name=op.f("ck_channel_adaptation_superseded_has_time"),
        ),
        sa.CheckConstraint(
            "(status IN ('approved', 'rejected')) = (decided_at IS NOT NULL) OR status = 'superseded'",
            name=op.f("ck_channel_adaptation_decided_has_time"),
        ),
        sa.CheckConstraint(
            "author_type IN ('user', 'agent')", name=op.f("ck_channel_adaptation_author_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_channel_adaptation_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(copy) = 'object'", name=op.f("ck_channel_adaptation_copy_by_field")
        ),
        sa.CheckConstraint(
            "mode IN ('reuse', 'minor', 'convert', 'redevelop', 'original')",
            name=op.f("ck_channel_adaptation_mode_valid"),
        ),
        sa.CheckConstraint(
            "status <> 'rejected' OR decision_note IS NOT NULL",
            name=op.f("ck_channel_adaptation_rejected_says_why"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'in_qa', 'approved', 'rejected', 'superseded')",
            name=op.f("ck_channel_adaptation_status_valid"),
        ),
        sa.CheckConstraint(
            "cardinality(asset_version_ids) <= 20",
            name=op.f("ck_channel_adaptation_assets_limited"),
        ),
        sa.CheckConstraint("version >= 1", name=op.f("ck_channel_adaptation_version_positive")),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_execution_id"],
            ["agent_execution.organization_id", "agent_execution.id"],
            name=op.f("fk_channel_adaptation_organization_id_agent_execution_id_agent_execution"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "based_on_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name=op.f(
                "fk_channel_adaptation_organization_id_brand_id_based_on_id_channel_adaptation"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "brief_id"],
            ["content_brief.organization_id", "content_brief.brand_id", "content_brief.id"],
            name=op.f("fk_channel_adaptation_organization_id_brand_id_brief_id_content_brief"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "master_content_id"],
            ["master_content.organization_id", "master_content.brand_id", "master_content.id"],
            name=op.f(
                "fk_channel_adaptation_organization_id_brand_id_master_content_id_master_content"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_channel_adaptation_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_adaptation")),
        sa.UniqueConstraint(
            "brief_id",
            "channel",
            "format",
            "version",
            name=op.f("uq_channel_adaptation_brief_id_channel_format_version"),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_channel_adaptation_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_channel_adaptation_master",
        "channel_adaptation",
        ["master_content_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_channel_adaptation_organization_id"),
        "channel_adaptation",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_channel_adaptation_approved",
        "channel_adaptation",
        ["brief_id", "channel", "format"],
        unique=True,
        postgresql_where="status = 'approved'",
    )
    op.create_index(
        "uq_channel_adaptation_open",
        "channel_adaptation",
        ["brief_id", "channel", "format"],
        unique=True,
        postgresql_where="status IN ('draft', 'in_qa')",
    )
    enable_tenant_rls("channel_adaptation")
    grant_purge("channel_adaptation")
    grant_dml("channel_adaptation", delete=False)
    op.execute(
        """
        CREATE FUNCTION mos_channel_adaptation_fixed() RETURNS trigger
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
                RAISE EXCEPTION 'adaptation versions are never edited; write a new version'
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
                RAISE EXCEPTION 'a decided adaptation version cannot be changed'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER channel_adaptation_fixed BEFORE UPDATE ON channel_adaptation "
        "FOR EACH ROW EXECUTE FUNCTION mos_channel_adaptation_fixed()"
    )

    op.add_column("qa_review", sa.Column("channel_adaptation_id", sa.Uuid(), nullable=True))
    op.drop_constraint(op.f("ck_qa_review_subject_valid"), "qa_review", type_="check")
    op.drop_constraint(op.f("ck_qa_review_names_its_subject"), "qa_review", type_="check")
    op.create_check_constraint(
        op.f("ck_qa_review_subject_valid"),
        "qa_review",
        "subject_type IN ('content_brief', 'master_content', 'channel_adaptation')",
    )
    op.create_check_constraint(
        op.f("ck_qa_review_names_its_subject"),
        "qa_review",
        "(subject_type = 'content_brief') = (content_brief_id IS NOT NULL)"
        " AND (subject_type = 'master_content') = (master_content_id IS NOT NULL)"
        " AND (subject_type = 'channel_adaptation') = (channel_adaptation_id IS NOT NULL)",
    )
    op.create_index(
        "ix_qa_review_adaptation",
        "qa_review",
        ["channel_adaptation_id", "created_at"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_qa_review_organization_id_brand_id_channel_adaptation_id_channel_adaptation"),
        "qa_review",
        "channel_adaptation",
        ["organization_id", "brand_id", "channel_adaptation_id"],
        ["organization_id", "brand_id", "id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_qa_review_organization_id_brand_id_channel_adaptation_id_channel_adaptation"),
        "qa_review",
        type_="foreignkey",
    )
    op.drop_index("ix_qa_review_adaptation", table_name="qa_review")
    op.drop_constraint(op.f("ck_qa_review_names_its_subject"), "qa_review", type_="check")
    op.drop_constraint(op.f("ck_qa_review_subject_valid"), "qa_review", type_="check")
    op.drop_column("qa_review", "channel_adaptation_id")
    op.create_check_constraint(
        op.f("ck_qa_review_subject_valid"),
        "qa_review",
        "subject_type IN ('content_brief', 'master_content')",
    )
    op.create_check_constraint(
        op.f("ck_qa_review_names_its_subject"),
        "qa_review",
        "(subject_type = 'content_brief') = (content_brief_id IS NOT NULL)"
        " AND (subject_type = 'master_content') = (master_content_id IS NOT NULL)",
    )
    op.execute("DROP TRIGGER channel_adaptation_fixed ON channel_adaptation")
    op.execute("DROP FUNCTION mos_channel_adaptation_fixed()")
    op.drop_index(
        "uq_channel_adaptation_open",
        table_name="channel_adaptation",
        postgresql_where="status IN ('draft', 'in_qa')",
    )
    op.drop_index(
        "uq_channel_adaptation_approved",
        table_name="channel_adaptation",
        postgresql_where="status = 'approved'",
    )
    op.drop_index(op.f("ix_channel_adaptation_organization_id"), table_name="channel_adaptation")
    op.drop_index("ix_channel_adaptation_master", table_name="channel_adaptation")
    op.drop_table("channel_adaptation")
