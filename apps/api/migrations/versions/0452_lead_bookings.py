"""lead bookings

Lead Hunter part 3 (backlog L.3.1): ``booking_setting`` (when a brand takes calls) and
``lead_booking`` (a call booked with a lead; two booked calls of a brand never start at the
same time), and the alert kind ``lead_call_booked``. Expand only.

Revision ID: 0452
Revises: 0440
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0452"
down_revision = "0440"
branch_labels = None
depends_on = None

TABLES = ("booking_setting", "lead_booking")
OLD_KINDS = (
    "'approval_waiting', 'budget_limit', 'competitor_change', 'complaint_review', 'summary', "
    "'lead_follow_up'"
)
NEW_KINDS = OLD_KINDS + ", 'lead_call_booked'"


def _kinds(kinds: str, *, not_valid: bool = False) -> None:
    op.drop_constraint(op.f("ck_alert_kind_valid"), "alert", type_="check")
    op.create_check_constraint(
        op.f("ck_alert_kind_valid"), "alert", f"kind IN ({kinds})", postgresql_not_valid=not_valid
    )


def upgrade() -> None:
    op.create_table(
        "booking_setting",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("taking", sa.Boolean(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("where", sa.String(length=300), nullable=False),
        sa.Column("call_minutes", sa.Integer(), nullable=False),
        sa.Column("gap_minutes", sa.Integer(), nullable=False),
        sa.Column("days_ahead", sa.Integer(), nullable=False),
        sa.Column("notice_hours", sa.Integer(), nullable=False),
        sa.Column("hours", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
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
            "call_minutes IN (15, 20, 30, 45, 60)", name=op.f("ck_booking_setting_call_valid")
        ),
        sa.CheckConstraint(
            "days_ahead BETWEEN 1 AND 30", name=op.f("ck_booking_setting_days_valid")
        ),
        sa.CheckConstraint(
            "gap_minutes IN (0, 5, 10, 15, 30)", name=op.f("ck_booking_setting_gap_valid")
        ),
        sa.CheckConstraint(
            "notice_hours BETWEEN 0 AND 72", name=op.f("ck_booking_setting_notice_valid")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_booking_setting_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["app_user.id"], name=op.f("fk_booking_setting_updated_by_app_user")
        ),
        sa.PrimaryKeyConstraint("brand_id", name=op.f("pk_booking_setting")),
    )
    op.create_index(
        op.f("ix_booking_setting_organization_id"),
        "booking_setting",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "lead_booking",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("via", sa.String(length=10), nullable=False),
        sa.Column("booked_by", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.String(length=500), nullable=True),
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
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
            name=op.f("ck_lead_booking_cancel_has_time"),
        ),
        sa.CheckConstraint(
            "(via = 'team') = (booked_by IS NOT NULL)", name=op.f("ck_lead_booking_team_has_person")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_lead_booking_realm_valid")
        ),
        sa.CheckConstraint(
            "status IN ('booked', 'cancelled')", name=op.f("ck_lead_booking_status_valid")
        ),
        sa.CheckConstraint("via IN ('page', 'team')", name=op.f("ck_lead_booking_via_valid")),
        sa.CheckConstraint(
            "email IS NOT NULL OR phone IS NOT NULL", name=op.f("ck_lead_booking_reachable")
        ),
        sa.CheckConstraint("ends_at > starts_at", name=op.f("ck_lead_booking_ends_after_start")),
        sa.ForeignKeyConstraint(
            ["booked_by"], ["app_user.id"], name=op.f("fk_lead_booking_booked_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "lead_id"],
            ["lead.organization_id", "lead.brand_id", "lead.id"],
            name=op.f("fk_lead_booking_organization_id_brand_id_lead_id_lead"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_lead_booking_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lead_booking")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_lead_booking_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        "ix_lead_booking_lead",
        "lead_booking",
        ["lead_id", sa.literal_column("starts_at DESC")],
        unique=False,
    )
    op.create_index(
        op.f("ix_lead_booking_organization_id"), "lead_booking", ["organization_id"], unique=False
    )
    op.create_index(
        "ux_lead_booking_start",
        "lead_booking",
        ["brand_id", "starts_at"],
        unique=True,
        postgresql_where=sa.text("status = 'booked'"),
    )
    for table in TABLES:
        enable_tenant_rls(table)
        grant_purge(table)
        # Calls are cancelled, never deleted by the app; brand deletion cascades.
        grant_dml(table, delete=False)
    _kinds(NEW_KINDS)


def downgrade() -> None:
    # Booking hours and booked calls are lost; leads stay (a booked lead keeps its stage).
    _kinds(OLD_KINDS, not_valid=True)
    for table in reversed(TABLES):
        op.drop_table(table)
