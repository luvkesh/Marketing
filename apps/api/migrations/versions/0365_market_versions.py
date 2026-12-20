"""market places and market versions (backlog L.2, L.3)

``market.places``: the states and cities inside the market's country (``mos.core.places``;
none: the whole country). ``content_translation.market_id``: a language version for one of
the brand's markets (its prices in the market's currency); versions and the approved one
are now unique per adaptation, language and market (no market counting as one), with NULLS
NOT DISTINCT (PostgreSQL 15+). Odia, Assamese and Urdu join the brand languages.

Revision ID: 0365
Revises: 0311
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0365"
down_revision = "0311"
branch_labels = None
depends_on = None

OLD = ("en-IN", "hi-IN", "ta-IN", "te-IN", "bn-IN", "mr-IN", "gu-IN", "kn-IN", "ml-IN", "pa-IN")
NEW = (*OLD, "or-IN", "as-IN", "ur-IN")


def _list(values: tuple[str, ...]) -> str:
    return ", ".join(repr(v) for v in values)


def _languages(values: tuple[str, ...]) -> None:
    for table, name, check in (
        (
            "brand_language",
            "ck_brand_language_languages_valid",
            f"languages <@ ARRAY[{_list(values)}]::varchar[] AND main_language = ANY(languages)",
        ),
        ("brand_language", "ck_brand_language_main_valid", f"main_language IN ({_list(values)})"),
        (
            "content_translation",
            "ck_content_translation_language_valid",
            f"language IN ({_list(values)})",
        ),
    ):
        op.drop_constraint(op.f(name), table, type_="check")
        op.create_check_constraint(op.f(name), table, check)


def upgrade() -> None:
    _languages(NEW)
    op.add_column(
        "market",
        sa.Column(
            "places",
            postgresql.ARRAY(sa.String(length=100)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_market_places_count"), "market", "cardinality(places) <= 50"
    )
    op.create_unique_constraint(
        op.f("uq_market_organization_id_brand_id_id"),
        "market",
        ["organization_id", "brand_id", "id"],
    )
    op.add_column("content_translation", sa.Column("market_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_content_translation_market",
        "content_translation",
        "market",
        ["organization_id", "brand_id", "market_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.drop_constraint(
        "uq_content_translation_adaptation_id_language_version", "content_translation"
    )
    op.create_unique_constraint(
        "uq_content_translation_version",
        "content_translation",
        ["adaptation_id", "language", "market_id", "version"],
        postgresql_nulls_not_distinct=True,
    )
    op.drop_index(
        "uq_content_translation_approved",
        table_name="content_translation",
        postgresql_where="status = 'approved'",
    )
    op.create_index(
        "uq_content_translation_approved",
        "content_translation",
        ["adaptation_id", "language", "market_id"],
        unique=True,
        postgresql_where="status = 'approved'",
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    # Market versions go with their markets (they have no place in the old shape).
    op.execute("DELETE FROM content_translation WHERE market_id IS NOT NULL")
    op.drop_index(
        "uq_content_translation_approved",
        table_name="content_translation",
        postgresql_where="status = 'approved'",
    )
    op.create_index(
        "uq_content_translation_approved",
        "content_translation",
        ["adaptation_id", "language"],
        unique=True,
        postgresql_where="status = 'approved'",
    )
    op.drop_constraint("uq_content_translation_version", "content_translation")
    op.create_unique_constraint(
        "uq_content_translation_adaptation_id_language_version",
        "content_translation",
        ["adaptation_id", "language", "version"],
    )
    op.drop_constraint("fk_content_translation_market", "content_translation", type_="foreignkey")
    op.drop_column("content_translation", "market_id")
    op.drop_constraint(op.f("uq_market_organization_id_brand_id_id"), "market")
    op.drop_constraint(op.f("ck_market_places_count"), "market", type_="check")
    op.drop_column("market", "places")
    # Versions and settings in the three added languages have no place in the old checks.
    op.execute("DELETE FROM content_translation WHERE language IN ('or-IN', 'as-IN', 'ur-IN')")
    op.execute(
        "UPDATE brand_language SET languages = array_remove(array_remove(array_remove("
        "languages, 'or-IN'), 'as-IN'), 'ur-IN')"
    )
    op.execute(
        "UPDATE brand_language SET main_language = 'en-IN', languages = "
        "array_append(languages, 'en-IN') WHERE NOT main_language = ANY(languages) "
        "AND NOT 'en-IN' = ANY(languages)"
    )
    op.execute(
        "UPDATE brand_language SET main_language = 'en-IN' WHERE NOT main_language = ANY(languages)"
    )
    _languages(OLD)
