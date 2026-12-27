"use client";

import { Button, FadeIn } from "@mos/ui";
import { useEffect, useId, useRef, useState } from "react";

import { announce, keepPlace } from "@/lib/focus";
import type { FormState } from "@/lib/form";

import { ActionForm } from "./action-form";

/**
 * A button that asks before it acts: the first press shows what will happen and a second,
 * clearly worded button to go ahead; "Keep it" steps back. For removals and other changes
 * a person should not make by a slip. Focus moves to the question when it opens, so a
 * keyboard or screen-reader user hears it, and back to the first button after "Keep it".
 * When it is done the result is announced, and focus goes to the section's heading if the
 * item went away with it.
 */
export function ConfirmAction({
  action,
  label,
  question,
  confirmLabel,
  cancelLabel = "Keep it",
  pendingLabel = "Working…",
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  /** The first button, e.g. "Remove". */
  label: string;
  /** What will happen, in a sentence or two. */
  question: string;
  /** The second button, e.g. "Yes, remove it". */
  confirmLabel: string;
  cancelLabel?: string;
  pendingLabel?: string;
}) {
  const [asking, setAsking] = useState(false);
  const opened = useRef(false);
  const group = useRef<HTMLDivElement>(null);
  const id = useId();
  const questionId = `${id}-question`;
  const buttonId = `${id}-ask`;
  useEffect(() => {
    // Not on the first render: only after a press, so a page load moves no focus.
    if (!opened.current && !asking) return;
    opened.current = true;
    document.getElementById(asking ? questionId : buttonId)?.focus();
  }, [asking, questionId, buttonId]);
  if (!asking) {
    return (
      <Button id={buttonId} type="button" variant="ghost" className="text-danger" onClick={() => setAsking(true)}>
        {label}
      </Button>
    );
  }
  return (
    <FadeIn className="basis-full">
      <div
        ref={group}
        role="group"
        // The item usually goes away with this question (and the form with it, before it can
        // say anything): from the press on, watch for that and put focus on the section's
        // heading instead of losing it to the page, and say it was done.
        onSubmitCapture={() => keepPlace(group.current, () => announce(`${label}: done.`)).restore()}
        aria-label={label}
        aria-describedby={questionId}
        className="flex flex-col gap-2 rounded-md border border-danger/25 bg-danger/5 p-3"
      >
        <p id={questionId} tabIndex={-1} className="text-[0.8125rem] outline-none">
          {question}
        </p>
        <div className="flex flex-wrap items-start gap-2">
          <ActionForm
            action={action}
            submitLabel={confirmLabel}
            pendingLabel={pendingLabel}
            variant="danger"
            className="flex flex-col gap-2"
          />
          <Button type="button" variant="secondary" onClick={() => setAsking(false)}>
            {cancelLabel}
          </Button>
        </div>
      </div>
    </FadeIn>
  );
}
