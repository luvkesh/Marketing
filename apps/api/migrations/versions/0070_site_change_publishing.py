"""site change publishing

``site_change`` learns publishing (backlog 6.1.4): an approved change is queued by a person
(``requested_by``, ``idempotency_key``), sent through the Action Gateway one attempt at a
time (the newest ``action_request_id``, ``attempts``), and is ``published`` only once the
CMS's read and the public address show it (``verified_at``, ``published_ref``,
``published_version``, ``url``); otherwise ``failed`` or ``unknown`` with a ``reason``. A
``rollback`` change writes back the page as a published change found it (or takes a new
page off the site) and marks that change ``rolled_back`` once it is published itself. One
change on its way to the site per page. The trigger now lets a change move only along those
steps, and keeps what was reviewed and who asked fixed once it is sent.

Revision ID: 0070
Revises: 0069
"""

import sqlalchemy as sa
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None

KINDS_OLD = "kind IN ('update', 'new')"
KINDS = "kind IN ('update', 'new', 'rollback')"
STATUSES_OLD = "status IN ('draft', 'in_review', 'approved', 'rejected', 'superseded')"
STATUSES = (
    "status IN ('draft', 'in_review', 'approved', 'rejected', 'superseded', 'queued', "
    "'awaiting_approval', 'unknown', 'published', 'failed', 'rolled_back')"
)
SENT = "status IN ('queued', 'awaiting_approval', 'unknown', 'published', 'failed', 'rolled_back')"
PAGE_OLD = (
    "(kind = 'update') = (page_ref IS NOT NULL AND before IS NOT NULL"
    " AND before_version IS NOT NULL AND before_hash IS NOT NULL)"
    " AND (kind = 'new') = (slug IS NOT NULL)"
)
PAGE = (
    "(kind IN ('update', 'rollback')) = (page_ref IS NOT NULL AND before IS NOT NULL"
    " AND before_version IS NOT NULL AND before_hash IS NOT NULL)"
    " AND (kind = 'new') = (slug IS NOT NULL)"
    " AND (kind = 'rollback') = (rollback_of_id IS NOT NULL)"
)
NEW_CHECKS = {
    "sent_was_approved": f"kind = 'rollback' OR NOT {SENT} OR decided_at IS NOT NULL",
    "sent_has_requester": (
        f"NOT {SENT} OR (requested_by IS NOT NULL AND idempotency_key IS NOT NULL)"
    ),
    "published_is_verified": (
        "status <> 'published' OR (verified_at IS NOT NULL AND published_ref IS NOT NULL)"
    ),
    "says_why": "status NOT IN ('failed', 'unknown') OR reason IS NOT NULL",
    "attempts_range": "attempts BETWEEN 0 AND 5",
}

FIXED = """
CREATE OR REPLACE FUNCTION mos_site_change_fixed() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    -- What review and publishing may set; everything else is the change as written.
    moving CONSTANT text[] := ARRAY['status', 'qa', 'submitted_at', 'decided_by',
        'decided_at', 'decision_note', 'superseded_by_id', 'superseded_at', 'updated_at',
        'idempotency_key', 'requested_by', 'requested_at', 'attempts', 'action_request_id',
        'published_ref', 'published_version', 'url', 'verified_at', 'reason'];
    reviewed CONSTANT text[] := ARRAY['submitted_at', 'decided_by', 'decided_at',
        'decision_note'];
    asked CONSTANT text[] := ARRAY['idempotency_key', 'requested_by', 'requested_at'];
    -- The steps a change may take.
    steps CONSTANT text[] := ARRAY['draft>in_review', 'draft>superseded',
        'in_review>approved', 'in_review>rejected', 'in_review>superseded',
        'approved>superseded', 'approved>queued',
        'queued>awaiting_approval', 'queued>unknown', 'queued>published', 'queued>failed',
        'awaiting_approval>queued', 'awaiting_approval>unknown',
        'awaiting_approval>published', 'awaiting_approval>failed',
        'unknown>queued', 'unknown>awaiting_approval', 'unknown>published', 'unknown>failed',
        'published>rolled_back', 'failed>rolled_back'];
BEGIN
    IF (to_jsonb(NEW) - moving) IS DISTINCT FROM (to_jsonb(OLD) - moving) THEN
        RAISE EXCEPTION 'site changes are never edited; write a newer draft'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> OLD.status AND NOT ((OLD.status || '>' || NEW.status) = ANY (steps)) THEN
        RAISE EXCEPTION 'a site change cannot go from % to %', OLD.status, NEW.status
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status NOT IN ('draft', 'in_review') AND (
        (SELECT jsonb_object_agg(k, to_jsonb(NEW) -> k) FROM unnest(reviewed) AS k)
        IS DISTINCT FROM
        (SELECT jsonb_object_agg(k, to_jsonb(OLD) -> k) FROM unnest(reviewed) AS k)
    ) THEN
        RAISE EXCEPTION 'a decided site change keeps its decision'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.idempotency_key IS NOT NULL AND (
        (SELECT jsonb_object_agg(k, to_jsonb(NEW) -> k) FROM unnest(asked) AS k)
        IS DISTINCT FROM
        (SELECT jsonb_object_agg(k, to_jsonb(OLD) -> k) FROM unnest(asked) AS k)
    ) THEN
        RAISE EXCEPTION 'who asked to publish a site change never changes'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status IN ('rejected', 'superseded', 'rolled_back')
        AND (to_jsonb(NEW) - 'updated_at') IS DISTINCT FROM (to_jsonb(OLD) - 'updated_at')
    THEN
        RAISE EXCEPTION 'a settled site change cannot be changed'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status IN ('published', 'failed') AND (
        (to_jsonb(NEW) - ARRAY['status', 'reason', 'updated_at'])
        IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status', 'reason', 'updated_at'])
    ) THEN
        RAISE EXCEPTION 'a published or failed site change only moves to rolled back'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""

FIXED_OLD = """
CREATE OR REPLACE FUNCTION mos_site_change_fixed() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    reviewing CONSTANT text[] := ARRAY['status', 'qa', 'submitted_at', 'decided_by',
        'decided_at', 'decision_note', 'superseded_by_id', 'superseded_at', 'updated_at'];
    finishing CONSTANT text[] := ARRAY['status', 'superseded_by_id', 'superseded_at',
        'updated_at'];
BEGIN
    IF (to_jsonb(NEW) - reviewing) IS DISTINCT FROM (to_jsonb(OLD) - reviewing) THEN
        RAISE EXCEPTION 'site changes are never edited; write a newer draft'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status IN ('approved', 'rejected', 'superseded') AND (
        (to_jsonb(NEW) - finishing) IS DISTINCT FROM (to_jsonb(OLD) - finishing)
        OR NOT (
            NEW.status = OLD.status
                AND NEW.superseded_at IS NOT DISTINCT FROM OLD.superseded_at
                AND NEW.superseded_by_id IS NOT DISTINCT FROM OLD.superseded_by_id
            OR OLD.status = 'approved' AND NEW.status = 'superseded'
        )
    ) THEN
        RAISE EXCEPTION 'a decided site change cannot be changed'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$
"""


def _replace_check(name: str, condition: str) -> None:
    op.drop_constraint(op.f(f"ck_site_change_{name}"), "site_change", type_="check")
    op.create_check_constraint(op.f(f"ck_site_change_{name}"), "site_change", condition)


def upgrade() -> None:
    op.alter_column(
        "site_change",
        "status",
        existing_type=sa.String(length=12),
        type_=sa.String(length=20),
        existing_nullable=False,
    )
    op.add_column("site_change", sa.Column("rollback_of_id", sa.Uuid(), nullable=True))
    op.add_column("site_change", sa.Column("idempotency_key", sa.String(length=200), nullable=True))
    op.add_column("site_change", sa.Column("requested_by", sa.Uuid(), nullable=True))
    op.add_column(
        "site_change", sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "site_change", sa.Column("attempts", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("site_change", sa.Column("action_request_id", sa.Uuid(), nullable=True))
    op.add_column("site_change", sa.Column("published_ref", sa.String(length=200), nullable=True))
    op.add_column(
        "site_change", sa.Column("published_version", sa.String(length=200), nullable=True)
    )
    op.add_column("site_change", sa.Column("url", sa.String(length=2000), nullable=True))
    op.add_column(
        "site_change", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("site_change", sa.Column("reason", sa.String(length=1000), nullable=True))
    op.create_index(
        "uq_site_change_in_flight",
        "site_change",
        ["site_id", "path"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'awaiting_approval', 'unknown')"),
    )
    op.create_unique_constraint(
        op.f("uq_site_change_organization_id_idempotency_key"),
        "site_change",
        ["organization_id", "idempotency_key"],
    )
    op.create_foreign_key(
        op.f("fk_site_change_organization_id_brand_id_rollback_of_id_site_change"),
        "site_change",
        "site_change",
        ["organization_id", "brand_id", "rollback_of_id"],
        ["organization_id", "brand_id", "id"],
    )
    op.create_foreign_key(
        op.f("fk_site_change_requested_by_app_user"),
        "site_change",
        "app_user",
        ["requested_by"],
        ["id"],
    )
    op.create_foreign_key(
        op.f("fk_site_change_organization_id_action_request_id_action_request"),
        "site_change",
        "action_request",
        ["organization_id", "action_request_id"],
        ["organization_id", "id"],
    )
    _replace_check("kind_valid", KINDS)
    _replace_check("status_valid", STATUSES)
    _replace_check("kind_has_its_page", PAGE)
    for name, condition in NEW_CHECKS.items():
        op.create_check_constraint(op.f(f"ck_site_change_{name}"), "site_change", condition)
    op.execute(FIXED)


def downgrade() -> None:
    op.execute(FIXED_OLD)
    for name in NEW_CHECKS:
        op.drop_constraint(op.f(f"ck_site_change_{name}"), "site_change", type_="check")
    _replace_check("kind_has_its_page", PAGE_OLD)
    _replace_check("status_valid", STATUSES_OLD)
    _replace_check("kind_valid", KINDS_OLD)
    op.drop_constraint(
        op.f("fk_site_change_organization_id_action_request_id_action_request"),
        "site_change",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_site_change_requested_by_app_user"), "site_change", type_="foreignkey"
    )
    op.drop_constraint(
        op.f("fk_site_change_organization_id_brand_id_rollback_of_id_site_change"),
        "site_change",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("uq_site_change_organization_id_idempotency_key"), "site_change", type_="unique"
    )
    op.drop_index(
        "uq_site_change_in_flight",
        table_name="site_change",
        postgresql_where=sa.text("status IN ('queued', 'awaiting_approval', 'unknown')"),
    )
    for column in (
        "reason",
        "verified_at",
        "url",
        "published_version",
        "published_ref",
        "action_request_id",
        "attempts",
        "requested_at",
        "requested_by",
        "idempotency_key",
        "rollback_of_id",
    ):
        op.drop_column("site_change", column)
    op.alter_column(
        "site_change",
        "status",
        existing_type=sa.String(length=20),
        type_=sa.String(length=12),
        existing_nullable=False,
    )
