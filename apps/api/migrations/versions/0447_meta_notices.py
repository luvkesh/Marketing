"""meta notices

First Hello part 4, step 1: Meta's webhooks. ``meta_notice`` keeps each change Meta tells
us about on a connected Instagram account or Facebook Page (a comment, a private message,
a deleted or edited one) for the organization whose account it is, once: the key makes a
change Meta sends again a repeat. Nothing a customer wrote is kept here. A tenant table
(row security; rows are removed with their account or organization).

Meta sends to one address for every account, so the account its notice names is found
through ``mos_meta_accounts``, which runs as its owner and answers for one channel and
account id at a time: nothing can be listed through it. The owner reads
``integration_account`` through a policy of its own, as in 0244. Expand only.

Revision ID: 0447
Revises: 0453
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import APP_ROLE, enable_tenant_rls, grant_dml, grant_purge

revision = "0447"
down_revision = "0453"
branch_labels = None
depends_on = None

FUNCTION = "mos_meta_accounts(text, text)"


def upgrade() -> None:
    op.create_table(
        "meta_notice",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("field", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("ref", sa.String(length=200), nullable=False),
        sa.Column("parent_ref", sa.String(length=200), nullable=True),
        sa.Column("key", sa.String(length=300), nullable=False),
        sa.Column("happened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(length=10), nullable=False),
        sa.Column("resource", sa.String(length=40), nullable=True),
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
            "kind IN ('comment', 'message', 'message_deleted', 'message_edited')",
            name=op.f("ck_meta_notice_kind_valid"),
        ),
        sa.CheckConstraint(
            "outcome IN ('read', 'kept')", name=op.f("ck_meta_notice_outcome_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "integration_account_id"],
            [
                "integration_account.organization_id",
                "integration_account.brand_id",
                "integration_account.id",
            ],
            name=op.f(
                "fk_meta_notice_organization_id_brand_id_integration_account_id_integration_account"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_meta_notice_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_meta_notice")),
        sa.UniqueConstraint(
            "organization_id",
            "integration_account_id",
            "key",
            name=op.f("uq_meta_notice_organization_id_integration_account_id_key"),
        ),
    )
    op.create_index(
        op.f("ix_meta_notice_organization_id"), "meta_notice", ["organization_id"], unique=False
    )
    enable_tenant_rls("meta_notice")
    grant_dml("meta_notice", delete=False)
    grant_purge("meta_notice")
    # The function runs as its owner (the role running migrations), which the table's
    # forced row security also binds: a read policy of its own, as in 0244.
    op.execute(
        "CREATE POLICY integration_account_meta_lookup ON integration_account "
        "FOR SELECT TO CURRENT_USER USING (true)"
    )
    op.execute(
        """
        CREATE FUNCTION mos_meta_accounts(p_channel text, p_ref text)
        RETURNS TABLE (organization_id uuid, brand_id uuid, id uuid, platform text)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT a.organization_id, a.brand_id, a.id, a.platform::text
            FROM public.integration_account a
            WHERE a.channel = p_channel AND a.account_ref = p_ref AND a.status = 'connected'
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.execute("DROP POLICY integration_account_meta_lookup ON integration_account")
    op.drop_table("meta_notice")
