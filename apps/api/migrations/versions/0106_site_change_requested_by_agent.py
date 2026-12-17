"""site change requested by agent

Auto-live (backlog 6.9.3): ``site_change.requested_by_agent``, the agent (``id@version``)
the Action Gateway is asked as when a trend page goes live under the brand's autonomy
setting rather than a person's request. Only a new blog post carries one, and only such a
change may go from in review straight to queued (the gateway then decides, in code, instead
of a person approving the change); who asked never changes once set, as before.

Revision ID: 0106
Revises: 0105
"""

import sqlalchemy as sa
from alembic import op

revision = "0106"
down_revision = "0105"
branch_labels = None
depends_on = None

CHECK = "requested_by_agent IS NULL OR (kind = 'new' AND page_kind = 'post')"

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
        'published_ref', 'published_version', 'url', 'verified_at', 'reason',
        'requested_by_agent'];
    reviewed CONSTANT text[] := ARRAY['submitted_at', 'decided_by', 'decided_at',
        'decision_note'];
    asked CONSTANT text[] := ARRAY['idempotency_key', 'requested_by', 'requested_at',
        'requested_by_agent'];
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
    -- A trend page in review goes live under the brand's autonomy setting (6.9.3).
    IF NEW.status <> OLD.status AND NOT ((OLD.status || '>' || NEW.status) = ANY (steps))
        AND NOT (OLD.status = 'in_review' AND NEW.status = 'queued'
            AND NEW.requested_by_agent IS NOT NULL)
    THEN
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


def upgrade() -> None:
    op.add_column(
        "site_change", sa.Column("requested_by_agent", sa.String(length=80), nullable=True)
    )
    op.create_check_constraint(op.f("ck_site_change_agent_asks_for_posts"), "site_change", CHECK)
    op.execute(FIXED)


def downgrade() -> None:
    op.execute(FIXED_OLD)
    op.drop_constraint(op.f("ck_site_change_agent_asks_for_posts"), "site_change", type_="check")
    op.drop_column("site_change", "requested_by_agent")
