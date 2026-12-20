"""contact timeline indexes

Indexes only, nothing is written: what a contact's timeline (``mos.leads.timeline``) and
lead score read, without scanning the brand's rows.

- ``ix_customer_order_customer``: a brand's orders by customer reference and time (a
  contact's orders are matched by the references of their email address and phone number);
- ``ix_email_message_contact``, ``ix_whatsapp_broadcast_message_contact``: a contact's
  emails and broadcast messages;
- ``ix_community_comment_author``: one author's messages (a WhatsApp contact's).

Revision ID: 0290
Revises: 0305
"""

import sqlalchemy as sa
from alembic import op

revision = "0290"
down_revision = "0305"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_customer_order_customer",
        "customer_order",
        ["brand_id", "customer_ref", "ordered_at"],
        postgresql_where=sa.text("customer_ref IS NOT NULL"),
    )
    op.create_index("ix_email_message_contact", "email_message", ["contact_id", "created_at"])
    op.create_index(
        "ix_whatsapp_broadcast_message_contact",
        "whatsapp_broadcast_message",
        ["contact_id", "created_at"],
    )
    op.create_index(
        "ix_community_comment_author",
        "community_comment",
        ["brand_id", "author_ref", "commented_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_community_comment_author", table_name="community_comment")
    op.drop_index("ix_whatsapp_broadcast_message_contact", table_name="whatsapp_broadcast_message")
    op.drop_index("ix_email_message_contact", table_name="email_message")
    op.drop_index("ix_customer_order_customer", table_name="customer_order")
