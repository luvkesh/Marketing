"""team sharing (Team Megaphone)

Staff share the business's approved posts from their own accounts, by their own choice
(owner, 2026-12-28: "All 10 are good"; ``mos.advocacy``). ``share_member`` keeps who chose
to take part, ``share_pack`` each approved post offered to the team, ``share_link`` each
person's own tracked link for a post (a ``tracked_link`` of the new placement ``staff``) and
``share_tap_day`` how often a person opened a platform's share screen for a post, per day
and channel (a count only). Expand only; packs are closed and members leave, never deleted.

Revision ID: 0470
Revises: 0475
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0470"
down_revision = "0475"
branch_labels = None
depends_on = None

PLACEMENTS = "'whatsapp', 'instagram', 'facebook', 'email', 'website', 'poster', 'other'"
CHANNELS = (
    "'whatsapp', 'x', 'threads', 'telegram', 'bluesky', 'facebook', 'linkedin', 'instagram',"
    " 'phone', 'copy'"
)


def _placements(values: str, *, not_valid: bool = False) -> None:
    op.drop_constraint(op.f("ck_tracked_link_placement_valid"), "tracked_link", type_="check")
    op.create_check_constraint(
        op.f("ck_tracked_link_placement_valid"),
        "tracked_link",
        f"placement IN ({values})",
        postgresql_not_valid=not_valid,
    )


def _stamps() -> list[sa.Column[object]]:
    return [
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
    ]


def upgrade() -> None:
    _placements(PLACEMENTS + ", 'staff'")
    op.create_table(
        "share_member",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        *_stamps(),
        sa.CheckConstraint(
            "(status = 'left') = (left_at IS NOT NULL)",
            name=op.f("ck_share_member_left_has_time"),
        ),
        sa.CheckConstraint(
            "status IN ('joined', 'left')", name=op.f("ck_share_member_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name=op.f("fk_share_member_organization_id_organization"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_share_member_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("organization_id", "user_id", name=op.f("pk_share_member")),
    )
    op.create_table(
        "share_pack",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("adaptation_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        *_stamps(),
        sa.CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL)",
            name=op.f("ck_share_pack_closed_has_time"),
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_share_pack_realm_valid")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'closed')", name=op.f("ck_share_pack_status_valid")
        ),
        sa.CheckConstraint("url LIKE 'https://%'", name=op.f("ck_share_pack_url_https")),
        sa.CheckConstraint("length(title) > 0", name=op.f("ck_share_pack_title_given")),
        sa.ForeignKeyConstraint(
            ["closed_by"], ["app_user.id"], name=op.f("fk_share_pack_closed_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_share_pack_created_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "adaptation_id"],
            [
                "channel_adaptation.organization_id",
                "channel_adaptation.brand_id",
                "channel_adaptation.id",
            ],
            name=op.f("fk_share_pack_organization_id_brand_id_adaptation_id_channel_adaptation"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_share_pack_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_share_pack")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_share_pack_organization_id_brand_id_id"),
        ),
    )
    op.create_index("ix_share_pack_brand", "share_pack", ["brand_id", "status", "created_at"])
    op.create_index(op.f("ix_share_pack_organization_id"), "share_pack", ["organization_id"])
    op.create_index(
        "uq_share_pack_active",
        "share_pack",
        ["adaptation_id"],
        unique=True,
        postgresql_where="status = 'active'",
    )
    op.create_table(
        "share_link",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("pack_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tracked_link_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "pack_id"],
            ["share_pack.organization_id", "share_pack.brand_id", "share_pack.id"],
            name=op.f("fk_share_link_organization_id_brand_id_pack_id_share_pack"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "tracked_link_id"],
            ["tracked_link.organization_id", "tracked_link.brand_id", "tracked_link.id"],
            name=op.f("fk_share_link_organization_id_brand_id_tracked_link_id_tracked_link"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_share_link_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_share_link_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_share_link")),
        sa.UniqueConstraint(
            "organization_id",
            "tracked_link_id",
            name=op.f("uq_share_link_organization_id_tracked_link_id"),
        ),
        sa.UniqueConstraint("pack_id", "user_id", name=op.f("uq_share_link_pack_id_user_id")),
    )
    op.create_index(op.f("ix_share_link_organization_id"), "share_link", ["organization_id"])
    op.create_index("ix_share_link_user", "share_link", ["brand_id", "user_id"])
    op.create_table(
        "share_tap_day",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("pack_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=12), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("taps", sa.Integer(), nullable=False),
        sa.CheckConstraint(f"channel IN ({CHANNELS})", name=op.f("ck_share_tap_day_channel_valid")),
        sa.CheckConstraint("taps >= 1", name=op.f("ck_share_tap_day_taps_counted")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "pack_id"],
            ["share_pack.organization_id", "share_pack.brand_id", "share_pack.id"],
            name=op.f("fk_share_tap_day_organization_id_brand_id_pack_id_share_pack"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"], name=op.f("fk_share_tap_day_user_id_app_user")
        ),
        sa.PrimaryKeyConstraint(
            "pack_id", "user_id", "channel", "day", name=op.f("pk_share_tap_day")
        ),
    )
    op.create_index("ix_share_tap_day_brand", "share_tap_day", ["brand_id", "day"])
    op.create_index(op.f("ix_share_tap_day_organization_id"), "share_tap_day", ["organization_id"])
    for table in ("share_member", "share_pack", "share_link", "share_tap_day"):
        enable_tenant_rls(table)
        grant_purge(table)
        # Members leave and packs close; nothing is deleted but by an organization purge.
        grant_dml(table, delete=False)


def downgrade() -> None:
    op.drop_table("share_tap_day")
    op.drop_table("share_link")
    op.drop_table("share_pack")
    op.drop_table("share_member")
    # The people's own links stay as tracked links; the old check holds for new rows only.
    _placements(PLACEMENTS, not_valid=True)
