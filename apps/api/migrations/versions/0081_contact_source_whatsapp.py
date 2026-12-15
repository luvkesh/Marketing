"""contact source whatsapp

A contact can now come from WhatsApp (backlog 6.6.3): a customer who sends the brand's
WhatsApp number a message becomes a contact (``source`` ``whatsapp``) with no consent, so
the inbox can answer them by their number and a STOP from them is recorded against it.
Messaging the brand is not consent to marketing. Expand only: the downgrade keeps such
contacts and checks only new rows against the old list.

Revision ID: 0081
Revises: 0080
"""

from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None

NAME = "ck_contact_source_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "contact", type_="check")
    op.create_check_constraint(
        op.f(NAME), "contact", "source IN ('manual', 'import', 'form', 'whatsapp')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(NAME), "contact", type_="check")
    op.execute(
        f"ALTER TABLE contact ADD CONSTRAINT {NAME} "
        "CHECK (source IN ('manual', 'import', 'form')) NOT VALID"
    )
