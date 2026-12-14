"""research web capture

A person can ask for a public web page to be read into research (backlog 3.1.3). The worker
fetches it once, honouring robots.txt and refusing private addresses, and stores the bytes
and the text read from them; the page then becomes a ``web_page`` source with that snapshot,
its hash and the fetch time. ``research_capture`` records each request and its outcome; at
most one request per URL and brand waits at a time.

Revision ID: 0039
Revises: 0038
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

KINDS = "kind IN ('reference', 'knowledge_document', 'metric_calculation', 'web_page')"
OLD_KINDS = "kind IN ('reference', 'knowledge_document', 'metric_calculation')"


def upgrade() -> None:
    op.add_column(
        "research_source", sa.Column("snapshot_storage_key", sa.String(length=500), nullable=True)
    )
    op.add_column(
        "research_source", sa.Column("text_storage_key", sa.String(length=500), nullable=True)
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(op.f("ck_research_source_kind_valid"), "research_source", KINDS)
    op.create_check_constraint(
        op.f("ck_research_source_web_page_has_snapshot"),
        "research_source",
        "kind <> 'web_page' OR (url IS NOT NULL AND content_hash IS NOT NULL "
        "AND snapshot_storage_key IS NOT NULL)",
    )
    op.create_table(
        "research_capture",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("detail", sa.String(length=500), nullable=True),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(status = 'captured') = (source_id IS NOT NULL)",
            name=op.f("ck_research_capture_captured_has_source"),
        ),
        sa.CheckConstraint(
            "(status = 'requested') = (finished_at IS NULL)",
            name=op.f("ck_research_capture_finished_when_done"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'captured') OR reason IS NOT NULL",
            name=op.f("ck_research_capture_outcome_has_reason"),
        ),
        sa.CheckConstraint(
            "status IN ('requested', 'captured', 'refused', 'failed')",
            name=op.f("ck_research_capture_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "source_id"],
            [
                "research_source.organization_id",
                "research_source.brand_id",
                "research_source.id",
            ],
            name=op.f("fk_research_capture_organization_id_brand_id_source_id_research_source"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_research_capture_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_capture")),
    )
    op.create_index(
        "ix_research_capture_brand", "research_capture", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_research_capture_organization_id"),
        "research_capture",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_research_capture_waiting",
        "research_capture",
        ["organization_id", "brand_id", "url"],
        unique=True,
        postgresql_where=sa.text("status = 'requested'"),
    )
    enable_tenant_rls("research_capture")
    grant_purge("research_capture")
    # A request moves on (requested → captured, refused or failed) and is never deleted.
    grant_dml("research_capture", delete=False)


def downgrade() -> None:
    # Web page sources may be cited by findings; refuse rather than lose them.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM research_source WHERE kind = 'web_page') "
        "THEN RAISE EXCEPTION 'web page research sources exist; remove them first'; END IF; END $$"
    )
    op.drop_index(
        "uq_research_capture_waiting",
        table_name="research_capture",
        postgresql_where=sa.text("status = 'requested'"),
    )
    op.drop_index(op.f("ix_research_capture_organization_id"), table_name="research_capture")
    op.drop_index("ix_research_capture_brand", table_name="research_capture")
    op.drop_table("research_capture")
    op.drop_constraint(
        op.f("ck_research_source_web_page_has_snapshot"), "research_source", type_="check"
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(op.f("ck_research_source_kind_valid"), "research_source", OLD_KINDS)
    op.drop_column("research_source", "text_storage_key")
    op.drop_column("research_source", "snapshot_storage_key")
