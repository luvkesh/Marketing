import { Field, Input } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import type { FormState } from "@/lib/form";
import { whoElse } from "@/lib/team-names";

/**
 * "Back to draft" in a version's Decision card, in a part of its own so its message shows
 * under it and not under the Reject button above. Someone else's version needs a note
 * saying what to change (the API refuses it without, `note_required`); on your own version
 * no note is asked for.
 */
export function BackToDraft({
  action,
  yours,
  defaultNote,
  label = "What to change",
}: {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  yours: boolean;
  defaultNote?: string;
  label?: string;
}) {
  return (
    <div className="flex flex-col gap-2 border-t border-border pt-3" data-testid="back-to-draft">
      <ActionForm action={action} submitLabel="Back to draft" variant="secondary" className="flex flex-col gap-3">
        {yours ? (
          <p className="text-[0.8125rem] text-fg-muted">Take your version back to draft to change it.</p>
        ) : (
          <Field id="return-note" label={label} hint="Say what the writer should change.">
            <Input
              id="return-note"
              name="note"
              maxLength={2000}
              required
              pattern=".*\S.*"
              title="Say what to change."
              defaultValue={defaultNote}
            />
          </Field>
        )}
      </ActionForm>
    </div>
  );
}

/** In place of Approve and Reject for the person who wrote or sent the version, when
 * someone else on the team decides (ADR-030: the writer never decides then). */
export function WaitingForApprover({ approvers, what }: { approvers: string[] | null; what: string }) {
  return (
    <p className="text-[0.8125rem] text-fg-muted" data-testid="waiting-for-approver">
      You wrote or sent this {what}, so {whoElse(approvers)} approves or rejects it. You can still take it back to draft.
    </p>
  );
}
