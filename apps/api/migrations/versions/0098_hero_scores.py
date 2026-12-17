"""hero scores of verified posts

``hero_score`` (backlog 7.3.2): one verified post's ``hero_score@1`` on one day, with the
inputs it was computed from (its standings against its baseline and its QA results) and
each component's weight and value, so the score is computed again from the row alone.
Expand only.

Revision ID: 0098
Revises: 0093
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0098"
down_revision = "0093"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hero_score",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column("scorer", sa.String(length=30), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("score", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("coverage", sa.Integer(), nullable=False),
        sa.Column("candidate", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("components", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("computed_by", sa.Uuid(), nullable=True),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "(status = 'ok') = (score IS NOT NULL)", name=op.f("ck_hero_score_ok_has_score")
        ),
        sa.CheckConstraint(
            "NOT candidate OR status = 'ok'", name=op.f("ck_hero_score_candidate_is_scored")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_hero_score_realm_valid")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(components) = 'array'", name=op.f("ck_hero_score_components_listed")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(inputs) = 'object'", name=op.f("ck_hero_score_inputs_object")
        ),
        sa.CheckConstraint(
            "status = 'ok' OR reason IS NOT NULL", name=op.f("ck_hero_score_says_why")
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'unavailable')", name=op.f("ck_hero_score_status_valid")
        ),
        sa.CheckConstraint("coverage BETWEEN 0 AND 100", name=op.f("ck_hero_score_coverage_range")),
        sa.CheckConstraint(
            "score IS NULL OR score BETWEEN 0 AND 100", name=op.f("ck_hero_score_score_range")
        ),
        sa.ForeignKeyConstraint(
            ["computed_by"], ["app_user.id"], name=op.f("fk_hero_score_computed_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
            name=op.f("fk_hero_score_organization_id_brand_id_publication_id_publication"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_hero_score_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hero_score")),
        sa.UniqueConstraint(
            "publication_id",
            "scorer",
            "as_of",
            name=op.f("uq_hero_score_publication_id_scorer_as_of"),
        ),
    )
    op.create_index("ix_hero_score_brand_day", "hero_score", ["brand_id", "as_of"], unique=False)
    op.create_index(
        op.f("ix_hero_score_organization_id"), "hero_score", ["organization_id"], unique=False
    )
    enable_tenant_rls("hero_score")
    grant_purge("hero_score")
    grant_dml("hero_score", delete=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_hero_score_organization_id"), table_name="hero_score")
    op.drop_index("ix_hero_score_brand_day", table_name="hero_score")
    op.drop_table("hero_score")
