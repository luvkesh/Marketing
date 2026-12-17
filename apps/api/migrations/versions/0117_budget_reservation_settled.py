"""budget reservation settled

A committed reservation may be settled (backlog 6.6.2 part 3b): lowered to what its action
is now known to cost at most in its window (``settled_minor``, with ``settled_at``), so the
ledger counts that instead of ``amount_minor``. It is never raised again (a trigger): room
it gave back may already be held by another request. ``amount_minor`` keeps what was held.

A WhatsApp broadcast records when its cost became final (``cost_final_at``): no message of
it can still be charged.

Revision ID: 0117
Revises: 0116
"""

import sqlalchemy as sa
from alembic import op

revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None

TABLE = "budget_reservation"

SETTLED = """
CREATE OR REPLACE FUNCTION mos_budget_reservation_settled() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.amount_minor <> OLD.amount_minor THEN
        RAISE EXCEPTION 'a reservation keeps the amount it held'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.settled_minor IS NOT NULL
       AND (NEW.settled_minor IS NULL OR NEW.settled_minor > OLD.settled_minor) THEN
        RAISE EXCEPTION 'a settled reservation is never raised again'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("settled_minor", sa.BigInteger(), nullable=True))
    op.add_column(TABLE, sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        op.f("ck_budget_reservation_settled_complete"),
        TABLE,
        "(settled_minor IS NULL) = (settled_at IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_budget_reservation_settled_lower"),
        TABLE,
        "settled_minor IS NULL OR (settled_minor >= 0 AND settled_minor < amount_minor"
        " AND committed_at IS NOT NULL)",
    )
    op.execute(SETTLED)
    op.execute(
        "CREATE TRIGGER budget_reservation_settled BEFORE UPDATE ON budget_reservation"
        " FOR EACH ROW EXECUTE FUNCTION mos_budget_reservation_settled()"
    )
    op.add_column(
        "whatsapp_broadcast",
        sa.Column("cost_final_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("whatsapp_broadcast", "cost_final_at")
    op.execute("DROP TRIGGER budget_reservation_settled ON budget_reservation")
    op.execute("DROP FUNCTION mos_budget_reservation_settled()")
    op.drop_constraint(op.f("ck_budget_reservation_settled_lower"), TABLE, type_="check")
    op.drop_constraint(op.f("ck_budget_reservation_settled_complete"), TABLE, type_="check")
    op.drop_column(TABLE, "settled_at")
    op.drop_column(TABLE, "settled_minor")
