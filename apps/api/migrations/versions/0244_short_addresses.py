"""short addresses

Backlog P.1.5, ADR-028: ``short_address`` gives a tracked link, a brand's link page or a
payment link's page an 8-character code that is unique across all organizations, for
``<site>/l/<code>``. It is a tenant table (row security, no DELETE grant). Visitors are not
signed in, so the lookup of one code goes through ``mos_short_address``, which runs as its
owner and returns at most the one row with that code: nothing can be listed through it.
Expand only.

Revision ID: 0244
Revises: 0243
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import APP_ROLE, enable_tenant_rls, grant_dml, grant_purge

revision = "0244"
down_revision = "0243"
branch_labels = None
depends_on = None

FUNCTION = "mos_short_address(text)"


def upgrade() -> None:
    op.create_table(
        "short_address",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=8), nullable=False),
        sa.Column("kind", sa.String(length=3), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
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
        sa.CheckConstraint("code ~ '^[A-Z2-9]+$'", name=op.f("ck_short_address_code_format")),
        sa.CheckConstraint(
            "kind IN ('go', 'bio', 'pay')", name=op.f("ck_short_address_kind_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_short_address_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_short_address")),
        sa.UniqueConstraint("code", name=op.f("uq_short_address_code")),
        sa.UniqueConstraint(
            "organization_id",
            "kind",
            "target_id",
            name=op.f("uq_short_address_organization_id_kind_target_id"),
        ),
    )
    op.create_index(
        op.f("ix_short_address_organization_id"), "short_address", ["organization_id"], unique=False
    )
    enable_tenant_rls("short_address")
    grant_dml("short_address", delete=False)
    grant_purge("short_address")
    # The function runs as its owner (the role running migrations). The table forces row
    # security on its owner too, so the owner gets a read policy of its own, as in 0035.
    op.execute(
        "CREATE POLICY short_address_lookup ON short_address FOR SELECT TO CURRENT_USER "
        "USING (true)"
    )
    op.execute(
        """
        CREATE FUNCTION mos_short_address(p_code text)
        RETURNS TABLE (organization_id uuid, kind text, target_id uuid)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT s.organization_id, s.kind::text, s.target_id
            FROM public.short_address s WHERE s.code = p_code
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.execute("DROP POLICY short_address_lookup ON short_address")
    op.drop_table("short_address")
