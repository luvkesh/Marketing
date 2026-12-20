"""stock library

Free stock libraries (backlog 4.3.4): an asset may now be a sound (``kind`` ``audio``),
and a version may be copied from a free library (``origin`` ``stock``), its licence and
credit recorded as the asset's licence. Only the two check constraints change.

Revision ID: 0340
Revises: 0256
"""

from alembic import op

revision = "0340"
down_revision = "0256"
branch_labels = None
depends_on = None


def _replace(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def upgrade() -> None:
    _replace(
        "creative_asset",
        "ck_creative_asset_kind_valid",
        "kind IN ('image', 'logo', 'video', 'template', 'audio')",
    )
    _replace(
        "asset_version",
        "ck_asset_version_origin_valid",
        "origin IN ('uploaded', 'generated', 'rendered', 'stock')",
    )


def downgrade() -> None:
    # Expand/contract: sounds and stock copies must be removed before going back.
    _replace(
        "asset_version",
        "ck_asset_version_origin_valid",
        "origin IN ('uploaded', 'generated', 'rendered')",
    )
    _replace(
        "creative_asset",
        "ck_creative_asset_kind_valid",
        "kind IN ('image', 'logo', 'video', 'template')",
    )
