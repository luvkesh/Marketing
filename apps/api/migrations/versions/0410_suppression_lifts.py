"""suppression lifts

A customer who sent STOP by mistake can be taken off the do-not-contact list, with a note
of proof, and the customer can rejoin on their own (owner, 2026-12-23): START on WhatsApp,
or "Subscribe me again" on the email unsubscribe page. The list stays a record: a lifted row
is kept with when and why (and who, when a person lifted it; none when the customer did),
and the address may be added again later, so the unique key covers only rows still in
force. The app role may set the three lift columns and nothing else of a row. Consent gains
the two ways a customer rejoins: ``resubscribe`` and ``whatsapp_start``.

Revision ID: 0410
Revises: 0405
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import APP_ROLE

revision = "0410"
down_revision = "0405"
branch_labels = None
depends_on = None

METHODS = (
    "'manual', 'import', 'form', 'double_opt_in', 'unsubscribe', 'whatsapp_stop',"
    " 'marketing_stopped'"
)
UNIQUE = "uq_suppression_organization_id_channel_address_hash"
IN_FORCE = "uq_suppression_in_force"


def upgrade() -> None:
    op.add_column("suppression", sa.Column("lifted_at", sa.DateTime(timezone=True)))
    op.add_column("suppression", sa.Column("lifted_by", sa.Uuid()))
    op.add_column("suppression", sa.Column("lift_note", sa.String(length=500)))
    op.create_foreign_key(
        op.f("fk_suppression_lifted_by_app_user"), "suppression", "app_user", ["lifted_by"], ["id"]
    )
    op.create_check_constraint(
        op.f("ck_suppression_lift_complete"),
        "suppression",
        "(lifted_at IS NULL AND lifted_by IS NULL AND lift_note IS NULL)"
        " OR (lifted_at IS NOT NULL AND lift_note IS NOT NULL)",
    )
    op.drop_constraint(UNIQUE, "suppression", type_="unique")
    op.create_index(
        IN_FORCE,
        "suppression",
        ["organization_id", "channel", "address_hash"],
        unique=True,
        postgresql_where=sa.text("lifted_at IS NULL"),
    )
    op.execute(f"GRANT UPDATE (lifted_at, lifted_by, lift_note) ON suppression TO {APP_ROLE}")
    op.drop_constraint(op.f("ck_consent_event_method_valid"), "consent_event", type_="check")
    op.create_check_constraint(
        op.f("ck_consent_event_method_valid"),
        "consent_event",
        f"method IN ({METHODS}, 'resubscribe', 'whatsapp_start')",
    )


def downgrade() -> None:
    # Fails while a consent recorded as resubscribe or whatsapp_start exists (consent is
    # append-only), so going back never drops one.
    op.drop_constraint(op.f("ck_consent_event_method_valid"), "consent_event", type_="check")
    op.create_check_constraint(
        op.f("ck_consent_event_method_valid"), "consent_event", f"method IN ({METHODS})"
    )
    op.execute(f"REVOKE UPDATE (lifted_at, lifted_by, lift_note) ON suppression FROM {APP_ROLE}")
    # Lifted rows go: the old key allows one row per address and a lifted row is not in
    # force; each lift stays in the audit log.
    op.execute("DELETE FROM suppression WHERE lifted_at IS NOT NULL")
    op.drop_index(IN_FORCE, table_name="suppression")
    op.create_unique_constraint(
        UNIQUE, "suppression", ["organization_id", "channel", "address_hash"]
    )
    op.drop_constraint(op.f("ck_suppression_lift_complete"), "suppression", type_="check")
    op.drop_constraint(op.f("fk_suppression_lifted_by_app_user"), "suppression", type_="foreignkey")
    op.drop_column("suppression", "lift_note")
    op.drop_column("suppression", "lifted_by")
    op.drop_column("suppression", "lifted_at")
