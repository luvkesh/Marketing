"""giveaways on a post with a draw anyone can check (Lucky Draw)

``giveaway``: one giveaway on one of the brand's published posts: prize, dates, entry rules,
its rules text (written once), the fingerprint of the draw's secret (shown from the start)
and the secret itself (shown only after the draw). ``giveaway_entry``: the qualifying
comments, frozen in order at the draw. ``giveaway_pick``: each winner picked, confirmed or set
aside with the reason (the next pick then comes from the same secret).

Revision ID: 0481
Revises: 0480
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0481"
down_revision = "0480"
branch_labels = None
depends_on = None


def _brand_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", "brand_id"],
        ["brand.organization_id", "brand.id"],
        name=op.f(f"fk_{table}_organization_id_brand_id_brand"),
        ondelete="CASCADE",
    )


def _now(name: str) -> sa.Column[object]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "giveaway",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("prize", sa.String(300), nullable=False),
        sa.Column("prize_value_minor", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("winners", sa.SmallInteger(), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column("integration_account_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(40), nullable=False),
        sa.Column("post_ref", sa.String(200), nullable=False),
        sa.Column("post_url", sa.String(1000), nullable=True),
        sa.Column("opens_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("keyword", sa.String(40), nullable=True),
        sa.Column("min_mentions", sa.SmallInteger(), nullable=False),
        sa.Column(
            "excluded",
            postgresql.ARRAY(sa.String(200)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("min_age", sa.SmallInteger(), nullable=False),
        sa.Column("residency", sa.String(100), nullable=False),
        sa.Column("claim_days", sa.SmallInteger(), nullable=False),
        sa.Column("tax_paid_by", sa.String(10), nullable=False),
        sa.Column("rules_text", sa.String(6000), nullable=False),
        sa.Column("seed_hash", sa.String(64), nullable=False),
        sa.Column("seed", sa.String(64), nullable=False),
        sa.Column("entries_hash", sa.String(64), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("drawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("drawn_by", sa.Uuid(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.String(500), nullable=True),
        sa.Column("data_realm", sa.String(10), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint(
            "status IN ('open', 'drawn', 'cancelled')", name=op.f("ck_giveaway_status_valid")
        ),
        sa.CheckConstraint(
            "tax_paid_by IN ('brand', 'winner')", name=op.f("ck_giveaway_tax_payer_valid")
        ),
        sa.CheckConstraint(
            "data_realm IN ('live', 'demo', 'test')", name=op.f("ck_giveaway_realm_valid")
        ),
        sa.CheckConstraint("winners BETWEEN 1 AND 10", name=op.f("ck_giveaway_winners_range")),
        sa.CheckConstraint("min_mentions BETWEEN 0 AND 3", name=op.f("ck_giveaway_mentions_range")),
        sa.CheckConstraint("min_age BETWEEN 13 AND 25", name=op.f("ck_giveaway_age_range")),
        sa.CheckConstraint(
            "claim_days BETWEEN 1 AND 30", name=op.f("ck_giveaway_claim_days_range")
        ),
        sa.CheckConstraint("closes_at > opens_at", name=op.f("ck_giveaway_closes_after_opening")),
        sa.CheckConstraint(
            "prize_value_minor IS NULL OR prize_value_minor >= 0",
            name=op.f("ck_giveaway_value_positive"),
        ),
        sa.CheckConstraint("cardinality(excluded) <= 50", name=op.f("ck_giveaway_excluded_limit")),
        sa.CheckConstraint(
            "seed_hash ~ '^[0-9a-f]+$' AND length(seed_hash) = 64",
            name=op.f("ck_giveaway_seed_hash_hex"),
        ),
        sa.CheckConstraint(
            "(status = 'drawn') = (drawn_at IS NOT NULL AND entries_hash IS NOT NULL)",
            name=op.f("ck_giveaway_drawn_complete"),
        ),
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL AND cancel_reason IS NOT NULL)",
            name=op.f("ck_giveaway_cancelled_complete"),
        ),
        _brand_fk("giveaway"),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "publication_id"],
            ["publication.organization_id", "publication.brand_id", "publication.id"],
            name=op.f("fk_giveaway_organization_id_brand_id_publication_id_publication"),
        ),
        sa.ForeignKeyConstraint(
            ["drawn_by"], ["app_user.id"], name=op.f("fk_giveaway_drawn_by_app_user")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_giveaway_created_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_giveaway")),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_giveaway_organization_id_brand_id_id"),
        ),
    )
    op.create_index(op.f("ix_giveaway_organization_id"), "giveaway", ["organization_id"])
    op.create_index(
        "ix_giveaway_brand",
        "giveaway",
        ["organization_id", "brand_id", sa.text("created_at DESC")],
    )
    enable_tenant_rls("giveaway")
    grant_purge("giveaway")
    grant_dml("giveaway", delete=False)

    op.create_table(
        "giveaway_entry",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("giveaway_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("comment_id", sa.Uuid(), nullable=True),
        sa.Column("platform_comment_id", sa.String(200), nullable=False),
        sa.Column("entry_hash", sa.String(64), nullable=False),
        sa.Column("author_ref", sa.String(200), nullable=False),
        sa.Column("author_name", sa.String(200), nullable=False),
        sa.Column("commented_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("position >= 1", name=op.f("ck_giveaway_entry_position_positive")),
        _brand_fk("giveaway_entry"),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "giveaway_id"],
            ["giveaway.organization_id", "giveaway.brand_id", "giveaway.id"],
            name=op.f("fk_giveaway_entry_organization_id_brand_id_giveaway_id_giveaway"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_giveaway_entry")),
        sa.UniqueConstraint(
            "giveaway_id", "position", name=op.f("uq_giveaway_entry_giveaway_id_position")
        ),
        sa.UniqueConstraint(
            "giveaway_id", "author_ref", name=op.f("uq_giveaway_entry_giveaway_id_author_ref")
        ),
        sa.UniqueConstraint(
            "organization_id",
            "brand_id",
            "id",
            name=op.f("uq_giveaway_entry_organization_id_brand_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_giveaway_entry_organization_id"), "giveaway_entry", ["organization_id"]
    )
    enable_tenant_rls("giveaway_entry")
    grant_purge("giveaway_entry")
    grant_dml("giveaway_entry", append_only=True)

    op.create_table(
        "giveaway_pick",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("giveaway_id", sa.Uuid(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("entry_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("set_aside_reason", sa.String(300), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        _now("created_at"),
        sa.CheckConstraint(
            "status IN ('picked', 'confirmed', 'set_aside')",
            name=op.f("ck_giveaway_pick_status_valid"),
        ),
        sa.CheckConstraint("round >= 1", name=op.f("ck_giveaway_pick_round_positive")),
        sa.CheckConstraint(
            "(status = 'set_aside') = (set_aside_reason IS NOT NULL)",
            name=op.f("ck_giveaway_pick_set_aside_has_reason"),
        ),
        _brand_fk("giveaway_pick"),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "giveaway_id"],
            ["giveaway.organization_id", "giveaway.brand_id", "giveaway.id"],
            name=op.f("fk_giveaway_pick_organization_id_brand_id_giveaway_id_giveaway"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "entry_id"],
            ["giveaway_entry.organization_id", "giveaway_entry.brand_id", "giveaway_entry.id"],
            name=op.f("fk_giveaway_pick_organization_id_brand_id_entry_id_giveaway_entry"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["app_user.id"], name=op.f("fk_giveaway_pick_decided_by_app_user")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_giveaway_pick")),
        sa.UniqueConstraint(
            "giveaway_id", "round", name=op.f("uq_giveaway_pick_giveaway_id_round")
        ),
        sa.UniqueConstraint(
            "giveaway_id", "entry_id", name=op.f("uq_giveaway_pick_giveaway_id_entry_id")
        ),
    )
    op.create_index(op.f("ix_giveaway_pick_organization_id"), "giveaway_pick", ["organization_id"])
    enable_tenant_rls("giveaway_pick")
    grant_purge("giveaway_pick")
    grant_dml("giveaway_pick", delete=False)


def downgrade() -> None:
    op.drop_table("giveaway_pick")
    op.drop_table("giveaway_entry")
    op.drop_table("giveaway")
