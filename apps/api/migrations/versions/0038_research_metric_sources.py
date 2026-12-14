"""research metric sources

A stored KPI calculation can be cited as a research source (backlog 3.1.2). Each source now
records the strongest evidence grade it supports (``max_grade``), fixed when it is recorded:
a calculation's depends on how its value was obtained, so it is no longer a property of the
kind alone. Existing sources get their kind's grade (reference C, knowledge document B).

Revision ID: 0038
Revises: 0037
"""

import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

FK = "fk_research_source_organization_id_metric_calculation_id_metric_calculation"


def upgrade() -> None:
    op.add_column("research_source", sa.Column("metric_calculation_id", sa.Uuid(), nullable=True))
    op.add_column("research_source", sa.Column("max_grade", sa.String(length=1), nullable=True))
    op.execute(
        "UPDATE research_source SET max_grade = CASE kind WHEN 'reference' THEN 'C' ELSE 'B' END"
    )
    op.alter_column("research_source", "max_grade", nullable=False)
    op.create_foreign_key(
        op.f(FK),
        "research_source",
        "metric_calculation",
        ["organization_id", "metric_calculation_id"],
        ["organization_id", "id"],
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(
        op.f("ck_research_source_kind_valid"),
        "research_source",
        "kind IN ('reference', 'knowledge_document', 'metric_calculation')",
    )
    op.create_check_constraint(
        op.f("ck_research_source_metric_kind_has_calculation"),
        "research_source",
        "(kind = 'metric_calculation') = (metric_calculation_id IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_research_source_max_grade_valid"),
        "research_source",
        "max_grade IN ('A', 'B', 'C', 'D')",
    )


def downgrade() -> None:
    # Metric sources may be cited by findings; refuse rather than lose them.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM research_source WHERE kind = 'metric_calculation') "
        "THEN RAISE EXCEPTION 'metric research sources exist; remove them first'; END IF; END $$"
    )
    op.drop_constraint(op.f("ck_research_source_max_grade_valid"), "research_source", type_="check")
    op.drop_constraint(
        op.f("ck_research_source_metric_kind_has_calculation"), "research_source", type_="check"
    )
    op.drop_constraint(op.f("ck_research_source_kind_valid"), "research_source", type_="check")
    op.create_check_constraint(
        op.f("ck_research_source_kind_valid"),
        "research_source",
        "kind IN ('reference', 'knowledge_document')",
    )
    op.drop_constraint(op.f(FK), "research_source", type_="foreignkey")
    op.drop_column("research_source", "max_grade")
    op.drop_column("research_source", "metric_calculation_id")
