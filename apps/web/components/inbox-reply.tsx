"use client";

import { Disclosure, Field, InlineAlert, Textarea } from "@mos/ui";
import { useRef, useState } from "react";

import type { FormState } from "@/lib/form";

import { ActionForm } from "./action-form";

/**
 * An inbox item's "Write a reply". Once the reply is queued the server shows the item as
 * "Reply on its way" and no longer offers the box; this keeps the box while the reply is on
 * its way to the server and then shows what was sent, with the "Queued" note, in its place.
 * Before, the box and its message vanished together and the reply looked lost.
 */
export function InboxReply({
  action,
  canReply,
  fieldId,
  draft,
  limit,
  hint,
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  canReply: boolean;
  fieldId: string;
  draft: string;
  /** The platform's longest reply, when it has one. */
  limit?: number;
  hint: string;
}) {
  const typed = useRef(draft);
  // The words pressed "Send reply" with: the box stays until the answer comes back.
  const [sending, setSending] = useState<string | null>(null);
  const [sent, setSent] = useState<{ text: string; note: string } | null>(null);
  if (sent) {
    return (
      <div data-testid="inbox-reply-sent">
        <InlineAlert tone="success" title={sent.note}>
          <p className="whitespace-pre-wrap wrap-anywhere">
            <span className="font-medium">Your reply: </span>
            {sent.text}
          </p>
        </InlineAlert>
      </div>
    );
  }
  if (!canReply && sending === null) return null;
  return (
    <Disclosure label="Write a reply" openLabel="Hide the reply" defaultOpen={Boolean(draft)} keepMounted>
      <div onSubmitCapture={() => setSending(typed.current)}>
        <ActionForm
          action={action}
          submitLabel="Send reply"
          resetOnSuccess
          className="mt-2"
          onSuccess={(state) => {
            if (state.ok) setSent({ text: sending ?? typed.current, note: state.ok });
          }}
        >
          <Field id={fieldId} label="Reply" hint={hint}>
            <Textarea
              id={fieldId}
              name="text"
              rows={draft ? 3 : 2}
              defaultValue={draft}
              maxLength={limit}
              required
              onChange={(event) => {
                typed.current = event.target.value;
              }}
            />
          </Field>
        </ActionForm>
      </div>
    </Disclosure>
  );
}
