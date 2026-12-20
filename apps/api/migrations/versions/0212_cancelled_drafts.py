"""a draft email campaign or WhatsApp broadcast can be cancelled

``POST …/email-campaigns/{id}/cancel`` and ``…/whatsapp-broadcasts/{id}/cancel`` accept a
draft, but the checks that tie "asked to send" to "not a draft" refused the row, so the
request ended in a server error. A cancelled row may now be one that was never asked to
send (no requester, key or reservation) as well as one that was. The new checks allow
every row the old ones did.

Going back puts the old checks on without validating existing rows, so drafts cancelled
meanwhile stay as they are.

Revision ID: 0212
Revises: 0260
"""

from alembic import op

revision = "0212"
down_revision = "0260"
branch_labels = None
depends_on = None

NOT_ASKED = "requested_by IS NULL AND requested_at IS NULL AND idempotency_key IS NULL"
REQUESTER = (
    f"CASE status WHEN 'draft' THEN ({NOT_ASKED}) WHEN 'cancelled' THEN true"
    f" ELSE NOT ({NOT_ASKED}) END"
)
OLD_REQUESTER = f"(status = 'draft') = ({NOT_ASKED})"
RESERVED = (
    "(currency IS NULL OR (reserved_minor > 0 AND send_until IS NOT NULL"
    " AND reserved_until >= send_until))"
)
RESERVATION = (
    "CASE status WHEN 'draft' THEN currency IS NULL WHEN 'cancelled' THEN true"
    f" ELSE currency IS NOT NULL END AND {RESERVED}"
)
OLD_RESERVATION = f"(status = 'draft') = (currency IS NULL) AND {RESERVED}"

CHECKS = (
    ("email_campaign", "sent_has_requester", REQUESTER, OLD_REQUESTER),
    ("whatsapp_broadcast", "sent_has_requester", REQUESTER, OLD_REQUESTER),
    ("whatsapp_broadcast", "sent_has_reservation", RESERVATION, OLD_RESERVATION),
)


def upgrade() -> None:
    for table, name, new, _ in CHECKS:
        op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
        op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, new)


def downgrade() -> None:
    for table, name, _, old in CHECKS:
        op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
        op.create_check_constraint(
            op.f(f"ck_{table}_{name}"), table, old, postgresql_not_valid=True
        )
