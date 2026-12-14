"""creative assets

The asset library (backlog 4.3.1): ``creative_asset`` is what people name, tag and search;
``asset_version`` keeps each version's bytes and checks (type from the bytes, malware scan,
SHA-256, image size and perceptual hash; generation metadata and cost for generated
versions). A brand keeps the same bytes once (a partial unique index over stored versions).
Assets are archived, never deleted, and versions only move through verification.

Revision ID: 0052
Revises: 0051
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "creative_asset",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("tags", postgresql.ARRAY(sa.String(length=50)), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("created_by_type", sa.String(length=10), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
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
            "created_by_type IN ('user', 'agent', 'system')",
            name=op.f("ck_creative_asset_actor_valid"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo')", name=op.f("ck_creative_asset_realm_valid")
        ),
        sa.CheckConstraint(
            "kind IN ('image', 'logo', 'video', 'template')",
            name=op.f("ck_creative_asset_kind_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived')", name=op.f("ck_creative_asset_status_valid")
        ),
        sa.CheckConstraint("cardinality(tags) <= 20", name=op.f("ck_creative_asset_tags_limited")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_creative_asset_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_creative_asset")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_creative_asset_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_creative_asset_brand", "creative_asset", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_creative_asset_organization_id"),
        "creative_asset",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_creative_asset_tags", "creative_asset", ["tags"], unique=False, postgresql_using="gin"
    )
    op.create_table(
        "asset_version",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("status_reason", sa.String(length=200), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("declared_type", sa.String(length=100), nullable=False),
        sa.Column("detected_type", sa.String(length=100), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("storage_key", sa.String(length=300), nullable=False),
        sa.Column("editable_source_storage_key", sa.String(length=300), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("phash", sa.String(length=16), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("duplicate_of_id", sa.Uuid(), nullable=True),
        sa.Column("similar_to", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("generation", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("cost_nanos", sa.BigInteger(), nullable=True),
        sa.Column("scan_status", sa.String(length=20), nullable=False),
        sa.Column("scan_engine", sa.String(length=50), nullable=True),
        sa.Column("scan_signature", sa.String(length=200), nullable=True),
        sa.Column("created_by_type", sa.String(length=10), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(status = 'duplicate') = (duplicate_of_id IS NOT NULL)",
            name=op.f("ck_asset_version_duplicate_names_it"),
        ),
        sa.CheckConstraint(
            "created_by_type IN ('user', 'agent', 'system')",
            name=op.f("ck_asset_version_actor_valid"),
        ),
        sa.CheckConstraint(
            "origin <> 'generated' OR generation IS NOT NULL",
            name=op.f("ck_asset_version_generated_says_how"),
        ),
        sa.CheckConstraint(
            "origin IN ('uploaded', 'generated', 'rendered')",
            name=op.f("ck_asset_version_origin_valid"),
        ),
        sa.CheckConstraint(
            "scan_status IN ('pending', 'clean', 'infected', 'not_scanned')",
            name=op.f("ck_asset_version_scan_valid"),
        ),
        sa.CheckConstraint(
            "status <> 'stored' OR (sha256 IS NOT NULL AND detected_type IS NOT NULL)",
            name=op.f("ck_asset_version_stored_is_hashed"),
        ),
        sa.CheckConstraint(
            "status IN ('awaiting_upload', 'verifying', 'stored', 'duplicate', 'rejected', 'quarantined', 'failed')",
            name=op.f("ck_asset_version_status_valid"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('rejected', 'quarantined', 'failed') OR status_reason IS NOT NULL",
            name=op.f("ck_asset_version_refusal_has_reason"),
        ),
        sa.CheckConstraint(
            "cost_nanos IS NULL OR cost_nanos >= 0", name=op.f("ck_asset_version_cost_not_negative")
        ),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_asset_version_size_positive")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_asset_version_version_positive")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "asset_id"],
            ["creative_asset.organization_id", "creative_asset.brand_id", "creative_asset.id"],
            name=op.f("fk_asset_version_organization_id_brand_id_asset_id_creative_asset"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "duplicate_of_id"],
            ["asset_version.organization_id", "asset_version.brand_id", "asset_version.id"],
            name=op.f("fk_asset_version_organization_id_brand_id_duplicate_of_id_asset_version"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_version")),
        sa.UniqueConstraint("asset_id", "version", name=op.f("uq_asset_version_asset_id_version")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_asset_version_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_asset_version_brand_phash", "asset_version", ["brand_id", "phash"], unique=False
    )
    op.create_index(
        op.f("ix_asset_version_organization_id"), "asset_version", ["organization_id"], unique=False
    )
    op.create_index(
        "uq_asset_version_brand_sha256",
        "asset_version",
        ["brand_id", "sha256"],
        unique=True,
        postgresql_where=sa.text("status = 'stored'"),
    )
    for table in ("creative_asset", "asset_version"):
        enable_tenant_rls(table)
        grant_purge(table)
        # Assets are archived and versions superseded; the app never deletes either.
        grant_dml(table, delete=False)


def downgrade() -> None:
    # Stored files are left in object storage; the organization purge removes them.
    op.drop_index(
        "uq_asset_version_brand_sha256",
        table_name="asset_version",
        postgresql_where=sa.text("status = 'stored'"),
    )
    op.drop_index(op.f("ix_asset_version_organization_id"), table_name="asset_version")
    op.drop_index("ix_asset_version_brand_phash", table_name="asset_version")
    op.drop_table("asset_version")
    op.drop_index("ix_creative_asset_tags", table_name="creative_asset", postgresql_using="gin")
    op.drop_index(op.f("ix_creative_asset_organization_id"), table_name="creative_asset")
    op.drop_index("ix_creative_asset_brand", table_name="creative_asset")
    op.drop_table("creative_asset")
