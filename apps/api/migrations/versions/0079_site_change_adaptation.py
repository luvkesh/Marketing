"""site change adaptation

``site_change.adaptation_id`` (backlog 6.4.1): a new page drafted from an approved website
adaptation (a blog post or a landing page) names it, so the content and its calendar
placement can show the page's state. Only new pages name one. Expand only.

Revision ID: 0079
Revises: 0078
"""

import sqlalchemy as sa
from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("site_change", sa.Column("adaptation_id", sa.Uuid(), nullable=True))
    op.create_index(
        "ix_site_change_adaptation",
        "site_change",
        ["adaptation_id"],
        unique=False,
        postgresql_where=sa.text("adaptation_id IS NOT NULL"),
    )
    op.create_foreign_key(
        op.f("fk_site_change_organization_id_brand_id_adaptation_id_channel_adaptation"),
        "site_change",
        "channel_adaptation",
        ["organization_id", "brand_id", "adaptation_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_check_constraint(
        op.f("ck_site_change_adaptation_is_new_page"),
        "site_change",
        "adaptation_id IS NULL OR kind = 'new'",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_site_change_adaptation_is_new_page"), "site_change", type_="check")
    op.drop_constraint(
        op.f("fk_site_change_organization_id_brand_id_adaptation_id_channel_adaptation"),
        "site_change",
        type_="foreignkey",
    )
    op.drop_index(
        "ix_site_change_adaptation",
        table_name="site_change",
        postgresql_where=sa.text("adaptation_id IS NOT NULL"),
    )
    op.drop_column("site_change", "adaptation_id")
