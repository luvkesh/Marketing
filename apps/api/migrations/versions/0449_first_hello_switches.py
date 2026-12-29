"""first hello switches

First Hello part 4, step 5b: four switches, Instagram and Facebook, comments and private
messages. ``first_hello_setting.channel``: a row for one platform (``instagram`` or
``facebook``) next to the brand's existing switch for all comments (``channel`` empty),
which is kept as it was; ``kind`` takes ``messages``, always for one platform. One row per
brand, kind and platform (empty platform counted once). ``first_hello_profile``: the name the
brand gives its assistant (none: "the automated assistant"), said when it tells customers they are talking to an automated
assistant. A tenant table (row security; rows go with their brand or organization).

Expand only. The downgrade removes what only this revision can have written (per-platform
rows, message switches, names) before it puts the old rules back.

Revision ID: 0449
Revises: 0448
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0449"
down_revision = "0448"
branch_labels = None
depends_on = None

SETTING = "first_hello_setting"


def upgrade() -> None:
    op.add_column(SETTING, sa.Column("channel", sa.String(length=20), nullable=True))
    op.drop_constraint(op.f("ck_first_hello_setting_kind_valid"), SETTING, type_="check")
    op.create_check_constraint(
        op.f("ck_first_hello_setting_kind_valid"),
        SETTING,
        "kind IN ('comments', 'reviews', 'messages')",
    )
    op.create_check_constraint(
        op.f("ck_first_hello_setting_channel_valid"),
        SETTING,
        "channel IS NULL OR channel IN ('instagram', 'facebook')",
    )
    op.create_check_constraint(
        op.f("ck_first_hello_setting_messages_per_platform"),
        SETTING,
        "kind <> 'messages' OR channel IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_first_hello_setting_reviews_whole_brand"),
        SETTING,
        "kind <> 'reviews' OR channel IS NULL",
    )
    op.drop_constraint(op.f("uq_first_hello_setting_brand_id"), SETTING, type_="unique")
    op.create_index(
        "uq_first_hello_setting_switch",
        SETTING,
        ["brand_id", "kind", "channel"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "first_hello_profile",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("assistant_name", sa.String(length=40), nullable=True),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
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
            "assistant_name IS NULL OR length(btrim(assistant_name)) > 0",
            name=op.f("ck_first_hello_profile_name_given"),
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"],
            ["app_user.id"],
            name=op.f("fk_first_hello_profile_changed_by_app_user"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_first_hello_profile_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_first_hello_profile")),
        sa.UniqueConstraint("brand_id", name=op.f("uq_first_hello_profile_brand_id")),
    )
    op.create_index(
        op.f("ix_first_hello_profile_organization_id"),
        "first_hello_profile",
        ["organization_id"],
        unique=False,
    )
    enable_tenant_rls("first_hello_profile")
    grant_dml("first_hello_profile", delete=False)
    grant_purge("first_hello_profile")


def downgrade() -> None:
    op.drop_table("first_hello_profile")
    op.execute(f"DELETE FROM {SETTING} WHERE channel IS NOT NULL")  # noqa: S608 (constant)
    op.drop_index("uq_first_hello_setting_switch", table_name=SETTING)
    op.create_unique_constraint(
        op.f("uq_first_hello_setting_brand_id"), SETTING, ["brand_id", "kind"]
    )
    for name in ("reviews_whole_brand", "messages_per_platform", "channel_valid", "kind_valid"):
        op.drop_constraint(op.f(f"ck_first_hello_setting_{name}"), SETTING, type_="check")
    op.create_check_constraint(
        op.f("ck_first_hello_setting_kind_valid"), SETTING, "kind IN ('comments', 'reviews')"
    )
    op.drop_column(SETTING, "channel")
