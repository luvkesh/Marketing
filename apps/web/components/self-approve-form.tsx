import { Field, Input } from "@mos/ui";
import type { ReactNode } from "react";

import type { FormState } from "@/lib/form";
import { SELF_APPROVE_CHECKED_LABEL, SELF_APPROVE_LABEL, SELF_APPROVE_NOTE, WITHDRAW_LABEL } from "@/lib/approvals";

import { ActionForm } from "./action-form";

/**
 * Approve your own request, for a one-person team (ADR-030): shown only when the API says
 * nobody else may decide it, and only with the tick. The API checks both again.
 */
export function SelfApproveForm({
  action,
  id,
  drafted = false,
  children,
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  id: string;
  /** Not something the person wrote (a website change, a budget, a connection): "I checked this". */
  drafted?: boolean;
  /** Hidden fields sent along. */
  children?: ReactNode;
}) {
  return (
    <ActionForm action={action} submitLabel="Approve" className="flex flex-col gap-2">
      {children}
      <p className="text-[0.8125rem] text-fg-muted">{SELF_APPROVE_NOTE}</p>
      <label htmlFor={id} className="flex items-center gap-2 text-sm">
        <input id={id} type="checkbox" name="self_approve" value="yes" required className="size-4" />
        {drafted ? SELF_APPROVE_CHECKED_LABEL : SELF_APPROVE_LABEL}
      </label>
    </ActionForm>
  );
}

/** The same tick inside an existing Approve form (Studio briefs, content, channel versions,
 * approved statements); ``note`` replaces the line above it. `drafted`: the person did not
 * write it themselves, so the tick does not say "I wrote this myself". */
export function SelfApproveTick({ id, note = SELF_APPROVE_NOTE, drafted = false }: { id: string; note?: string; drafted?: boolean }) {
  return (
    <div className="flex flex-col gap-1">
      <p className="text-[0.8125rem] text-fg-muted">{note}</p>
      <label htmlFor={id} className="flex items-center gap-2 text-sm">
        <input id={id} type="checkbox" name="self_approve" value="yes" required className="size-4" />
        {drafted ? SELF_APPROVE_CHECKED_LABEL : SELF_APPROVE_LABEL}
      </label>
    </div>
  );
}

/**
 * The person who asked takes their own request back, with a reason. Saying no to one's own
 * request is always allowed (only approving it needs someone else); it is recorded as
 * withdrawn.
 */
export function WithdrawForm({
  action,
  id,
  children,
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  id: string;
  /** Hidden fields sent along. */
  children?: ReactNode;
}) {
  return (
    <ActionForm action={action} submitLabel={WITHDRAW_LABEL} variant="secondary" className="flex flex-col gap-2">
      {children}
      <Field id={id} label="Why you are withdrawing it" hint="The AI and the team see why.">
        <Input id={id} name="comment" maxLength={1000} required pattern=".*\S.*" title="Write why you are withdrawing it." />
      </Field>
    </ActionForm>
  );
}
