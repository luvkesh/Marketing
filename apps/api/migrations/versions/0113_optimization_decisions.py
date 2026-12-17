"""optimization decisions

One evaluation of a paid campaign by decision scoring (backlog 8.2.2): the gate's result,
the candidates with their scores, the choice after hysteresis, its rationale, the data it
rests on, the weight set's version, the method versions and the inputs it was scored over
(replayable, P8 exit criterion 4). It only proposes; the action request and the observed
outcome come later. Expand only; never deleted (no DELETE grant).

Revision ID: 0113
Revises: 0108
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from mos.core.rls import enable_tenant_rls, grant_dml, grant_purge

revision = "0113"
down_revision = "0108"
branch_labels = None
depends_on = None

KINDS = ("insufficient_data", "hold", "change")
NAMES = ("keep", "scale_down", "scale_up", "pause", "swap")
STATUSES = ("proposed", "requested", "executed", "evaluated", "rejected", "superseded")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ck(name: str) -> str:
    return op.f(f"ck_optimization_decision_{name}")


def upgrade() -> None:
    op.create_table(
        "optimization_decision",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("ad_campaign_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("candidates", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("chosen", sa.String(length=12), nullable=True),
        sa.Column("challenger", sa.String(length=12), nullable=True),
        sa.Column("streak", sa.Integer(), nullable=False),
        sa.Column("rationale", sa.String(length=2000), nullable=False),
        sa.Column("reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("data_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("weight_set_id", sa.Uuid(), nullable=True),
        sa.Column("weights_version", sa.Integer(), nullable=True),
        sa.Column("gate", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("method_versions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("expected_outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("observed_outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("action_request_id", sa.Uuid(), nullable=True),
        sa.Column("data_realm", sa.String(length=10), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evaluated_by", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(_in("kind", KINDS), name=_ck("kind_valid")),
        sa.CheckConstraint(_in("status", STATUSES), name=_ck("status_valid")),
        sa.CheckConstraint(f"chosen IS NULL OR {_in('chosen', NAMES)}", name=_ck("chosen_valid")),
        sa.CheckConstraint(
            f"challenger IS NULL OR {_in('challenger', NAMES)}", name=_ck("challenger_valid")
        ),
        sa.CheckConstraint(
            "(kind = 'insufficient_data') = (chosen IS NULL)", name=_ck("chosen_given")
        ),
        sa.CheckConstraint("kind <> 'hold' OR chosen = 'keep'", name=_ck("hold_keeps")),
        sa.CheckConstraint("kind <> 'change' OR chosen <> 'keep'", name=_ck("change_changes")),
        sa.CheckConstraint(
            "streak >= 0 AND (challenger IS NULL) = (streak = 0)", name=_ck("streak_valid")
        ),
        sa.CheckConstraint("char_length(btrim(rationale)) >= 10", name=_ck("rationale_stated")),
        sa.CheckConstraint("jsonb_typeof(candidates) = 'array'", name=_ck("candidates_list")),
        sa.CheckConstraint("jsonb_typeof(data_refs) = 'array'", name=_ck("data_refs_list")),
        sa.CheckConstraint("jsonb_typeof(gate) = 'object'", name=_ck("gate_object")),
        sa.CheckConstraint("jsonb_typeof(inputs) = 'object'", name=_ck("inputs_object")),
        sa.CheckConstraint("jsonb_typeof(method_versions) = 'object'", name=_ck("methods_object")),
        sa.CheckConstraint(
            "expected_outcome IS NULL OR jsonb_typeof(expected_outcome) = 'object'",
            name=_ck("expected_object"),
        ),
        sa.CheckConstraint(
            "kind = 'insufficient_data' OR expected_outcome IS NOT NULL",
            name=_ck("expected_given"),
        ),
        sa.CheckConstraint("data_realm IN ('live', 'demo', 'test')", name=_ck("realm_valid")),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id"],
            ["brand.organization_id", "brand.id"],
            name=op.f("fk_optimization_decision_organization_id_brand_id_brand"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "brand_id", "ad_campaign_id"],
            ["ad_campaign.organization_id", "ad_campaign.brand_id", "ad_campaign.id"],
            name=op.f("fk_optimization_decision_organization_id_brand_id_ad_ca_6e94"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "weight_set_id"],
            ["objective_weight_set.organization_id", "objective_weight_set.id"],
            name=op.f("fk_optimization_decision_organization_id_weight_set_id__d1a3"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "action_request_id"],
            ["action_request.organization_id", "action_request.id"],
            name=op.f("fk_optimization_decision_organization_id_action_request_754f"),
        ),
        sa.ForeignKeyConstraint(
            ["evaluated_by"],
            ["app_user.id"],
            name=op.f("fk_optimization_decision_evaluated_by_app_user"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_optimization_decision")),
    )
    op.create_index(
        op.f("ix_optimization_decision_organization_id"),
        "optimization_decision",
        ["organization_id"],
    )
    op.create_index(
        "ix_optimization_decision_campaign",
        "optimization_decision",
        ["ad_campaign_id", "evaluated_at"],
    )
    op.create_index(
        "ix_optimization_decision_brand",
        "optimization_decision",
        ["organization_id", "brand_id", "evaluated_at"],
    )
    enable_tenant_rls("optimization_decision")
    grant_purge("optimization_decision")
    grant_dml("optimization_decision", delete=False)


def downgrade() -> None:
    op.drop_table("optimization_decision")
