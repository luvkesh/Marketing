"""custom roles

An organization's own named roles (backlog 9.1.2): ``custom_role`` holds each role's
current version (a subset of the built-in permissions, never an owner-only one, which a
check constraint also refuses), ``custom_role_version`` keeps every version as saved
(append-only), and ``membership`` may now hold the role ``custom`` with the custom role it
points at. Members read their own organizations' custom roles before an organization is
chosen (``member_read``, like ``organization``), so their permissions resolve at sign-in.
Expand only: existing memberships keep their built-in roles. The downgrade moves members
with a custom role to ``viewer`` (lower, never higher) before the column goes.

Revision ID: 0192
Revises: 0133
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge, ident

revision = "0192"
down_revision = "0133"
branch_labels = None
depends_on = None

BUILT_IN = "'owner', 'admin', 'marketer', 'approver', 'analyst', 'viewer'"
# A new owner-only permission needs a migration widening this constraint too
# (tests/test_custom_roles.py checks they match); the code refuses them regardless.
OWNER_ONLY = (
    "'brand.site_read', 'budget.manage', 'ingestion_keys.manage', 'org.delete', 'org.export'"
)


def _member_read(table: str) -> None:
    # Only while no organization is chosen (the sign-in lookup): inside an organization's
    # session the tenant policy alone applies, so another organization's roles stay hidden.
    # DDL takes no bind parameters; the identifier is checked by ident().
    policy = (
        f"CREATE POLICY member_read ON {ident(table)} FOR SELECT USING ("  # noqa: S608
        "mos_current_org() IS NULL AND organization_id IN ("
        "SELECT organization_id FROM membership "
        "WHERE user_id = mos_current_user() AND status = 'active'))"
    )
    op.execute(policy)  # nosemgrep


def upgrade() -> None:
    op.create_table(
        "custom_role",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("permissions", postgresql.ARRAY(sa.String(length=60)), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("status IN ('active', 'archived')", name=op.f("ck_custom_role_status")),
        sa.CheckConstraint("version >= 1", name=op.f("ck_custom_role_version_positive")),
        sa.CheckConstraint(
            "cardinality(permissions) >= 1", name=op.f("ck_custom_role_permissions_given")
        ),
        sa.CheckConstraint(
            f"NOT (permissions && ARRAY[{OWNER_ONLY}]::varchar[])",
            name=op.f("ck_custom_role_no_owner_only"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name=op.f("fk_custom_role_organization_id_organization"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_custom_role_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["app_user.id"], name=op.f("fk_custom_role_updated_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_custom_role")),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_custom_role_organization_id_id")
        ),
    )
    op.create_index(op.f("ix_custom_role_organization_id"), "custom_role", ["organization_id"])
    op.create_index(
        "uq_custom_role_active_name",
        "custom_role",
        ["organization_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "custom_role_version",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("change", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("permissions", postgresql.ARRAY(sa.String(length=60)), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "change IN ('created', 'updated', 'archived')",
            name=op.f("ck_custom_role_version_change"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name=op.f("fk_custom_role_version_organization_id_organization"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "role_id"],
            ["custom_role.organization_id", "custom_role.id"],
            name=op.f("fk_custom_role_version_organization_id_role_id_custom_role"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_custom_role_version_created_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_custom_role_version")),
        sa.UniqueConstraint(
            "role_id", "version", name=op.f("uq_custom_role_version_role_id_version")
        ),
    )
    op.create_index(
        op.f("ix_custom_role_version_organization_id"), "custom_role_version", ["organization_id"]
    )

    op.add_column("membership", sa.Column("custom_role_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_membership_organization_id_custom_role_id_custom_role"),
        "membership",
        "custom_role",
        ["organization_id", "custom_role_id"],
        ["organization_id", "id"],
    )
    op.drop_constraint("ck_membership_role", "membership", type_="check")
    op.create_check_constraint(
        op.f("ck_membership_role"), "membership", f"role IN ({BUILT_IN}, 'custom')"
    )
    op.create_check_constraint(
        op.f("ck_membership_custom_role"),
        "membership",
        "(role = 'custom') = (custom_role_id IS NOT NULL)",
    )

    for table in ("custom_role", "custom_role_version"):
        enable_tenant_rls(table)
        _member_read(table)
        grant_purge(table)
    grant_dml("custom_role", delete=False)
    grant_dml("custom_role_version", append_only=True)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_membership_custom_role"), "membership", type_="check")
    # Members with a custom role fall to viewer: lower, never higher.
    op.execute("UPDATE membership SET role = 'viewer', custom_role_id = NULL WHERE role = 'custom'")
    op.drop_constraint(op.f("ck_membership_role"), "membership", type_="check")
    op.create_check_constraint("ck_membership_role", "membership", f"role IN ({BUILT_IN})")
    op.drop_constraint(
        op.f("fk_membership_organization_id_custom_role_id_custom_role"),
        "membership",
        type_="foreignkey",
    )
    op.drop_column("membership", "custom_role_id")
    op.drop_table("custom_role_version")
    op.drop_table("custom_role")
