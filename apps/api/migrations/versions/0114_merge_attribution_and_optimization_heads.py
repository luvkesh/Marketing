"""merge the attribution and optimization decision heads

0109 (order touchpoints and attribution, 7.6.2) and 0113 (optimization decisions, 8.2.2)
both revise 0108 and reached main at the same time, leaving two heads. This revision joins
them and changes nothing; neither merged migration is edited.

Revision ID: 0114
Revises: 0109, 0113
"""

revision = "0114"
down_revision = ("0109", "0113")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
