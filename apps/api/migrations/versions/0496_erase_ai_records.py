"""erase ai records

First Hello part 4, PR 8 (owner 2026-12-30: "Rest data can be deleted"). When a customer's
data is erased at their request, the AI's records of the work it did on their comments and
messages go too: the model transcripts (append-only for the app) and the agent runs' outputs
that name any of those comments (the triage prompt names each comment by its id). The rows
stay, emptied, so usage and costs still add up.

``mos_erase_ai_records(brand, refs)`` runs as its owner, which the tables' forced row
security still binds to the caller's organization (``mos_current_org()``). Only the app role
may call it.

Expand only. The downgrade removes the function; what it emptied stays empty.

Revision ID: 0496
Revises: 0495
"""

from alembic import op

from mos.core.rls import APP_ROLE

revision = "0496"
down_revision = "0495"
branch_labels = None
depends_on = None

FUNCTION = "mos_erase_ai_records(uuid, text[])"


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION mos_erase_ai_records(p_brand uuid, p_refs text[])
        RETURNS TABLE (transcripts integer, runs integer)
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            n_transcripts integer;
            n_runs integer;
        BEGIN
            IF p_refs IS NULL OR cardinality(p_refs) = 0 THEN
                RETURN QUERY SELECT 0, 0;
                RETURN;
            END IF;
            UPDATE public.model_transcript t
            SET system = '', messages = '[]'::jsonb, answer = NULL, tool_calls = NULL
            WHERE t.brand_id = p_brand
              AND t.organization_id = public.mos_current_org()
              AND EXISTS (
                  SELECT 1 FROM unnest(p_refs) r
                  WHERE strpos(t.messages::text, r) > 0
                     OR strpos(coalesce(t.answer, ''), r) > 0
              );
            GET DIAGNOSTICS n_transcripts = ROW_COUNT;
            UPDATE public.agent_execution e
            SET output = CASE WHEN e.status = 'succeeded'
                              THEN '{"erased": true}'::jsonb ELSE NULL END,
                checks = NULL,
                validation = '{"version": 1, "issues": []}'::jsonb
            WHERE e.brand_id = p_brand
              AND e.organization_id = public.mos_current_org()
              AND e.output IS NOT NULL
              AND e.output <> '{"erased": true}'::jsonb
              AND EXISTS (
                  SELECT 1 FROM unnest(p_refs) r WHERE strpos(e.output::text, r) > 0
              );
            GET DIAGNOSTICS n_runs = ROW_COUNT;
            RETURN QUERY SELECT n_transcripts, n_runs;
        END
        $$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
