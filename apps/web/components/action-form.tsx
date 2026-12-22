"use client";

import { Button, InlineAlert, StepBar } from "@mos/ui";
import { usePathname, useSearchParams } from "next/navigation";
import { useActionState, useEffect, useRef, useState, useTransition, type ReactNode } from "react";

import type { FormState } from "@/lib/form";
import { fieldsOf } from "@/lib/form-fields";
import { stepUpHref, stepUpMessage, withKept } from "@/lib/step-up";

import { CopyField } from "./copy-field";

/**
 * A form bound to a server action, with pending state and the action's message.
 * Once the page is ready it submits through a transition (`onSubmit`), so a failed save keeps
 * what the person typed (React resets uncontrolled forms after an action by default).
 *
 * The form also names the action as its `action`, for a press made before the page is ready
 * (a slow phone, or "Approve" pressed straight from a link). React then renders a form the
 * browser can post by itself, and the action runs on the server with the page shown again
 * afterwards, its message included. Without it that press sent the form as a plain GET: the
 * page reloaded with the fields in its address and nothing was saved. React leaves the
 * `action` alone whenever `onSubmit` has handled the press, so nothing is sent twice.
 */
export function ActionForm({
  action,
  submitLabel,
  children,
  className,
  variant = "primary",
  resetOnSuccess = false,
  pendingLabel = "Saving…",
  onSuccess,
  bar,
  id,
  also,
  wrapLabel = false,
  submitAriaLabel,
  keepOnStepUp = [],
  size,
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  submitLabel: string;
  children?: ReactNode;
  className?: string;
  variant?: "primary" | "secondary" | "danger" | "danger-quiet";
  resetOnSuccess?: boolean;
  pendingLabel?: string;
  /** Called once with each successful result, e.g. to move a panel on to its next step. */
  onSuccess?: (state: FormState) => void;
  /** Puts the submit button in a glass step bar, with Back (`start`) and Skip or a hint (`end`) beside it. */
  bar?: { start?: ReactNode; end?: ReactNode; flat?: boolean };
  /** Lets fields elsewhere on the page join this form (their `form` attribute). */
  id?: string;
  /**
   * More buttons that send the same fields with one more value (`name=value`), e.g. "I sent
   * it" beside "Save the message", so what was typed goes with either button.
   */
  also?: { label: string; name: string; value: string; variant?: "primary" | "secondary" | "danger" }[];
  /** A long button label wraps onto a second line on a narrow screen instead of running off it. */
  wrapLabel?: boolean;
  /** The submit button's name for screen readers when its short label needs context ("Connect" → "Connect Instagram"). */
  submitAriaLabel?: string;
  /**
   * Fields whose typed values go into the address when the person leaves to confirm it's them,
   * so the page can fill them in again (it reads them from its query). Only for short, harmless
   * text, such as the emergency stop's reason.
   */
  keepOnStepUp?: readonly string[];
  /** The submit button's size: `sm` lines it up with the small buttons of a table row. */
  size?: "sm" | "md";
}) {
  const wrap = wrapLabel ? "h-auto min-h-10 max-w-full whitespace-normal py-2" : undefined;
  const [state, formAction, pending] = useActionState(action, {});
  const [, startTransition] = useTransition();
  const ref = useRef<HTMLFormElement>(null);
  const pathname = usePathname();
  const search = useSearchParams().toString();
  // After signing in again the person returns to this exact page, query included.
  const here = search ? `${pathname}?${search}` : pathname;
  // What was sent last, for `keepOnStepUp`.
  const [sent, setSent] = useState<FormData | null>(null);
  const succeeded = useRef(onSuccess);
  useEffect(() => {
    succeeded.current = onSuccess;
  }, [onSuccess]);
  useEffect(() => {
    if (resetOnSuccess && state.ok) ref.current?.reset();
    if (state.ok) succeeded.current?.(state);
  }, [state, resetOnSuccess]);
  // A form that is only a button (Pause, Check now) sits in a row with other things: its result
  // goes beside the button as one short line, so the row keeps its shape.
  const lone = !children && !bar && !also && className === undefined && !state.stepUp && !state.reveal && !state.details?.length;
  return (
    <form
      id={id}
      ref={ref}
      action={formAction}
      onSubmit={(event) => {
        event.preventDefault();
        // The button pressed adds its own name and value (one of `also`).
        const data = fieldsOf(event.currentTarget, (event.nativeEvent as SubmitEvent).submitter);
        if (keepOnStepUp.length) setSent(data);
        startTransition(() => formAction(data));
      }}
      className={className ?? (lone ? "flex flex-wrap items-center gap-x-3 gap-y-1" : "flex flex-col gap-4")}
    >
      {lone ? (
        <>
          <Button type="submit" variant={variant} size={size} disabled={pending} className={wrap} aria-label={pending ? undefined : submitAriaLabel}>
            {pending ? pendingLabel : submitLabel}
          </Button>
          {state.error ? <InlineAlert compact tone="danger" title={state.error} /> : null}
          {state.ok ? <InlineAlert compact tone="success" title={state.ok} /> : null}
        </>
      ) : (
        <>
          {state.stepUp ? (
            <InlineAlert tone="warning" title={stepUpMessage(submitLabel)}>
              <a className="font-medium underline" href={stepUpHref(withKept(here, sent, keepOnStepUp), state.stepUp.maxAge)}>
                Confirm it&apos;s you
              </a>
            </InlineAlert>
          ) : state.error ? (
            <InlineAlert tone="danger" title={state.error}>
              {state.details?.length ? (
                <ul className="list-disc pl-5">
                  {state.details.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              ) : null}
            </InlineAlert>
          ) : null}
          {state.ok ? (
            <InlineAlert tone="success" title={state.ok}>
              {/* A success can carry details too, e.g. an import's skipped rows and counts. */}
              {state.details?.length ? (
                <ul className="list-disc pl-5">
                  {state.details.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              ) : null}
            </InlineAlert>
          ) : null}
          {state.reveal ? <CopyField label={state.reveal.label} value={state.reveal.value} hint={state.reveal.hint} /> : null}
          {children}
          {(() => {
            const button = (
              <Button type="submit" variant={variant} size={size} disabled={pending} className={wrap} aria-label={pending ? undefined : submitAriaLabel}>
                {pending ? pendingLabel : submitLabel}
              </Button>
            );
            return bar ? (
              <StepBar start={bar.start} flat={bar.flat}>
                {bar.end}
                {button}
              </StepBar>
            ) : also ? (
              <div className="flex flex-wrap gap-2">
                {button}
                {also.map((b) => (
                  <Button key={b.value} type="submit" name={b.name} value={b.value} variant={b.variant ?? "secondary"} disabled={pending}>
                    {b.label}
                  </Button>
                ))}
              </div>
            ) : (
              <div>{button}</div>
            );
          })()}
        </>
      )}
    </form>
  );
}
