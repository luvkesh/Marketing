"""map grid

``map_grid_setup``, ``map_grid_check`` and ``map_grid_point`` (backlog "Map Grid"): where
the business comes in Google's local results at each point of a grid round its shop. Only
place IDs and positions worked out in code are kept (Google's terms).

Revision ID: 0485
Revises: 0436
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0485"
down_revision: str | None = "0436"
branch_labels = None
depends_on = None

TABLES = ("map_grid_setup", "map_grid_check", "map_grid_point")


def upgrade() -> None:
    op.create_table(
        "map_grid_check",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("keyword", sa.String(length=80), nullable=False),
        sa.Column("keyword_key", sa.String(length=80), nullable=False),
        sa.Column("checked_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("place_id", sa.String(length=300), nullable=False),
        sa.Column("size", sa.SmallInteger(), nullable=False),
        sa.Column("spacing_m", sa.Integer(), nullable=False),
        sa.Column("region", sa.String(length=2), nullable=False),
        sa.Column("language", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            "(status = 'done') = (finished_at IS NOT NULL)",
            name=op.f("ck_map_grid_check_done_has_time"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_map_grid_check_realm_valid")
        ),
        sa.CheckConstraint(
            "status IN ('running', 'done')", name=op.f("ck_map_grid_check_status_valid")
        ),
        sa.CheckConstraint("size IN (3, 5, 7, 9)", name=op.f("ck_map_grid_check_size_valid")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_map_grid_check_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_map_grid_check_requested_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_map_grid_check")),
        sa.UniqueConstraint(
            "brand_id",
            "data_realm",
            "keyword_key",
            "checked_on",
            name=op.f("uq_map_grid_check_brand_id_data_realm_keyword_key_checked_on"),
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_map_grid_check_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_map_grid_check_brand", "map_grid_check", ["brand_id", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_map_grid_check_organization_id"),
        "map_grid_check",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "map_grid_setup",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("place_id", sa.String(length=300), nullable=True),
        sa.Column("keywords", postgresql.ARRAY(sa.String(length=80)), nullable=False),
        sa.Column("size", sa.SmallInteger(), nullable=False),
        sa.Column("spacing_m", sa.Integer(), nullable=False),
        sa.Column("region", sa.String(length=2), nullable=False),
        sa.Column("language", sa.String(length=10), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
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
        sa.CheckConstraint("region ~ '^[A-Z][A-Z]$'", name=op.f("ck_map_grid_setup_region_iso")),
        sa.CheckConstraint("size IN (3, 5, 7, 9)", name=op.f("ck_map_grid_setup_size_valid")),
        sa.CheckConstraint(
            "spacing_m BETWEEN 100 AND 5000", name=op.f("ck_map_grid_setup_spacing_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_map_grid_setup_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["app_user.id"], name=op.f("fk_map_grid_setup_updated_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_map_grid_setup")),
        sa.UniqueConstraint("brand_id", name=op.f("uq_map_grid_setup_brand_id")),
    )
    op.create_index(
        op.f("ix_map_grid_setup_organization_id"),
        "map_grid_setup",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "map_grid_point",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("check_id", sa.Uuid(), nullable=False),
        sa.Column("row", sa.SmallInteger(), nullable=False),
        sa.Column("col", sa.SmallInteger(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=True),
        sa.Column("seen", sa.SmallInteger(), nullable=True),
        sa.Column("top_place_ids", postgresql.ARRAY(sa.String(length=300)), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.Column("ranked_at", sa.DateTime(timezone=True), nullable=True),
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
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_map_grid_point_realm_valid")
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR reason IS NOT NULL", name=op.f("ck_map_grid_point_says_why")
        ),
        sa.CheckConstraint(
            "status <> 'ranked' OR (seen IS NOT NULL AND (position IS NULL OR position <= seen))",
            name=op.f("ck_map_grid_point_ranked_has_facts"),
        ),
        sa.CheckConstraint(
            "status IN ('waiting', 'ranked', 'failed')", name=op.f("ck_map_grid_point_status_valid")
        ),
        sa.CheckConstraint(
            "position IS NULL OR position >= 1", name=op.f("ck_map_grid_point_position_valid")
        ),
        sa.CheckConstraint("row >= 0 AND col >= 0", name=op.f("ck_map_grid_point_cell_valid")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "check_id"],
            ["map_grid_check.organization_id", "map_grid_check.brand_id", "map_grid_check.id"],
            name=op.f("fk_map_grid_point_organization_id_brand_id_check_id_map_grid_check"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_map_grid_point_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_map_grid_point")),
        sa.UniqueConstraint(
            "check_id", "row", "col", name=op.f("uq_map_grid_point_check_id_row_col")
        ),
    )
    op.create_index(
        "ix_map_grid_point_check", "map_grid_point", ["check_id", "row", "col"], unique=False
    )
    op.create_index(
        op.f("ix_map_grid_point_organization_id"),
        "map_grid_point",
        ["organization_id"],
        unique=False,
    )
    for table in TABLES:
        enable_tenant_rls(table)
        grant_purge(table)
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_map_grid_point_organization_id"), table_name="map_grid_point")
    op.drop_index("ix_map_grid_point_check", table_name="map_grid_point")
    op.drop_table("map_grid_point")
    op.drop_index(op.f("ix_map_grid_setup_organization_id"), table_name="map_grid_setup")
    op.drop_table("map_grid_setup")
    op.drop_index(op.f("ix_map_grid_check_organization_id"), table_name="map_grid_check")
    op.drop_index("ix_map_grid_check_brand", table_name="map_grid_check")
    op.drop_table("map_grid_check")
