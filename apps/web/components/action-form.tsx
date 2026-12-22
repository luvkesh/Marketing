"use client";

import { Button, InlineAlert, StepBar } from "@mos/ui";
import { unstable_isUnrecognizedActionError, usePathname, useSearchParams } from "next/navigation";
import { useActionState, useEffect, useRef, useState, useTransition, type ReactNode } from "react";

import type { FormState } from "@/lib/form";
import { fieldsOf, ownFields } from "@/lib/form-fields";
import { RESUME_FLAG, formIdentity, isOldPageError, typedFields, type ResumeEntry, type ResumeReason } from "@/lib/form-resume";
import { stepUpHref } from "@/lib/step-up";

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
 *
 * Presses once the page is ready go through a second action state that wraps the action, so
 * a page left open across an app update reloads instead of failing (`lib/form-resume.ts`).
 * The form's own `action` stays the server action itself: only that one can be posted by the
 * browser before the page is ready.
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
  confirmOnSave = true,
  resumeKey,
  submitAriaLabel,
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
  /**
   * When the API asks for a fresh sign-in (MFA step-up), Save goes straight to "Confirm it's
   * you" and, back on the page, saves again by itself with what was typed (owner, 2026-12-22:
   * "the re-auth process should be on the Save button"). Off shows the link to press instead.
   */
  confirmOnSave?: boolean;
  /**
   * Tells this form apart from others with the same button on the page when nothing hidden
   * does (a list of "Lift this pause"), so it is this form that saves again after confirming.
   * Without it, Save goes on by itself only when no other form on the page looks the same.
   */
  resumeKey?: string;
  /** The submit button's name for screen readers when its short label needs context ("Connect" → "Connect Instagram"). */
  submitAriaLabel?: string;
  /** The submit button's size: `sm` lines it up with the small buttons of a table row. */
  size?: "sm" | "md";
}) {
  const wrap = wrapLabel ? "h-auto min-h-10 max-w-full whitespace-normal py-2" : undefined;
  const ref = useRef<HTMLFormElement>(null);
  const lastSubmitter = useRef<[string, string] | undefined>(undefined);
  const pathname = usePathname();
  const search = useSearchParams().toString();
  // After signing in again the person returns to this exact page, query included.
  const here = search ? `${pathname}?${search}` : pathname;
  const [restored, setRestored] = useState<ResumeReason | null>(null);
  const mark = `${submitLabel}|${resumeKey ?? id ?? ""}`;
  // Whether a save can go on to "Confirm it's you" and come back to this very form.
  const [alike, setAlike] = useState(false);
  // Saved again by itself after confirming: if the API still asks, the link is shown instead
  // of going round again.
  const [confirmedOnce, setConfirmedOnce] = useState(false);
  /**
   * Has the web server keep what was typed (a sealed cookie, never the browser's storage), to
   * put back after the page is left and opened again. Resolves either way: when it could not
   * be kept the person types again, as before.
   */
  const keep = async (reason: ResumeReason): Promise<void> => {
    const form = ref.current;
    if (!form) return;
    const hidden = hiddenOf(form);
    const entry: ResumeEntry = {
      reason,
      path: pathname,
      identity: formIdentity(mark, hidden),
      fields: typedFields(ownFields(new FormData(form)).entries(), new Set(hidden.map(([n]) => n))),
      ...(lastSubmitter.current ? { submitter: lastSubmitter.current } : {}),
      at: Date.now(),
    };
    await fetch("/form-resume", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ keep: entry }),
    }).catch(() => undefined);
  };
  // A press before the page was ready: the server answered with this form's result.
  const [posted, postedAction] = useActionState(action, {});
  const [submitted, setSubmitted] = useState(false);
  const [sent, formAction, pending] = useActionState(async (prev: FormState, data: FormData): Promise<FormState> => {
    try {
      return await action(prev, data);
    } catch (error) {
      // A new version of the app went live while this page was open: its save is gone from
      // the server. Reload into the new version and put back what was typed.
      if (unstable_isUnrecognizedActionError(error) || isOldPageError(error)) {
        await keep("update");
        window.location.reload();
        return { error: "The app was just updated. Reloading the page…" };
      }
      throw error;
    }
  }, {});
  const state = submitted ? sent : posted;
  const [, startTransition] = useTransition();
  const succeeded = useRef(onSuccess);
  useEffect(() => {
    succeeded.current = onSuccess;
  }, [onSuccess]);
  useEffect(() => {
    if (resetOnSuccess && state.ok) ref.current?.reset();
    if (state.ok) succeeded.current?.(state);
  }, [state, resetOnSuccess]);
  // The message shows above the fields. After a press at the bottom of a long form (a phone)
  // it was off screen and the press seemed to do nothing: bring it into view when it is not.
  useEffect(() => {
    if (!state.error && !state.ok && !state.stepUp) return;
    const message = ref.current?.querySelector<HTMLElement>(':scope > [data-slot="alert"]');
    if (!message) return;
    const box = message.getBoundingClientRect();
    if (box.top < 0 || box.bottom > window.innerHeight) message.scrollIntoView({ block: "center" });
  }, [state]);
  // Save asked for a fresh sign-in: go there now, and save again on the way back.
  const stepUpTo = confirmOnSave && !alike && state.stepUp ? stepUpHref(here, state.stepUp.maxAge) : null;
  useEffect(() => {
    const form = ref.current;
    if (!stepUpTo || confirmedOnce || !form || twinsOf(form, mark).length) return;
    void keep("step_up").then(() => window.location.assign(stepUpTo));
    // `keep` reads the form as it is now; it is not a dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stepUpTo, confirmedOnce]);
  // Back on the page after confirming, or after an update reloaded it: put back what was typed.
  useEffect(() => {
    const form = ref.current;
    if (!form) return;
    if (twinsOf(form, mark).length) {
      // Another form here looks the same: never guess which one to save again.
      setAlike(true);
      return;
    }
    // Only the flag is readable here; the fields come back from the web server, once.
    if (!document.cookie.split("; ").some((c) => c === `${RESUME_FLAG}=1`)) return;
    const identity = formIdentity(mark, hiddenOf(form));
    void fetch("/form-resume", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ take: { path: pathname, identity } }),
    })
      .then((r) => (r.ok ? (r.json() as Promise<{ entry: ResumeEntry | null }>) : { entry: null }))
      .catch(() => ({ entry: null }))
      .then(({ entry }) => {
        if (!entry || !form.isConnected) return;
        putBack(form, entry.fields);
        setRestored(entry.reason);
        if (entry.reason === "step_up") {
          setConfirmedOnce(true);
          const button = entry.submitter
            ? [...form.querySelectorAll("button")].find((b) => b.name === entry.submitter![0] && b.value === entry.submitter![1])
            : undefined;
          form.requestSubmit(button ?? null);
        }
      });
    // Once, when the form first shows.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // A form that is only a button (Pause, Check now) sits in a row with other things: its result
  // goes beside the button as one short line, so the row keeps its shape.
  const lone = !children && !bar && !also && className === undefined && !state.stepUp && !state.reveal && !state.details?.length;
  return (
    <form
      id={id}
      ref={ref}
      data-action-form={mark}
      action={postedAction}
      onSubmit={(event) => {
        event.preventDefault();
        // The button pressed adds its own name and value (one of `also`).
        const submitter = (event.nativeEvent as SubmitEvent).submitter;
        const button = submitter instanceof HTMLButtonElement ? submitter : null;
        lastSubmitter.current = button?.name ? [button.name, button.value] : undefined;
        setRestored(null);
        setSubmitted(true);
        const data = fieldsOf(event.currentTarget, button);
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
          {restored === "update" && !state.error && !state.ok ? (
            <InlineAlert compact tone="info" title="The app was just updated. Press it again." />
          ) : null}
        </>
      ) : (
        <>
          {children}
          {restored === "update" && !state.error && !state.ok ? (
            <InlineAlert tone="info" title="The app was just updated, so the page reloaded. What you typed is back: press the button again." />
          ) : null}
          {stepUpTo && !confirmedOnce ? (
            <InlineAlert tone="warning" title="Taking you to confirm it's you. You come back here and it saves.">
              <a className="font-medium underline" href={stepUpTo}>
                Confirm it&apos;s you
              </a>
            </InlineAlert>
          ) : state.stepUp ? (
            <InlineAlert tone="warning" title={state.error ?? "Confirm it's you"}>
              <a className="font-medium underline" href={stepUpHref(here, state.stepUp.maxAge)}>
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

/** Other forms on the page with the same button and hidden fields as `form`. */
function twinsOf(form: HTMLFormElement, mark: string): HTMLFormElement[] {
  const identity = formIdentity(mark, hiddenOf(form));
  return [...document.querySelectorAll<HTMLFormElement>("form[data-action-form]")].filter(
    (f) => f !== form && formIdentity(f.dataset.actionForm ?? "", hiddenOf(f)) === identity,
  );
}

/** The fields the server filled in, which tell this form apart from others on the page. */
function hiddenOf(form: HTMLFormElement): [string, string][] {
  // React's own fields ($ACTION…) name the build's action ids, which change with an update.
  return [...form.querySelectorAll<HTMLInputElement>('input[type="hidden"][name]')]
    .filter((i) => !i.name.startsWith("$ACTION"))
    .map((i) => [i.name, i.value]);
}

/** Puts typed values back into the form's own fields (not the hidden ones the server set). */
function putBack(form: HTMLFormElement, fields: readonly [string, string][]): void {
  for (const element of [...form.elements]) {
    if (!(element instanceof HTMLInputElement || element instanceof HTMLSelectElement || element instanceof HTMLTextAreaElement)) continue;
    if (!element.name) continue;
    if (element instanceof HTMLInputElement) {
      if (element.type === "hidden" || element.type === "file") continue;
      if (element.type === "checkbox" || element.type === "radio") {
        // An unticked box is not sent at all, so missing from what was kept means unticked.
        element.checked = fields.some(([n, v]) => n === element.name && v === element.value);
        continue;
      }
    }
    if (element instanceof HTMLSelectElement && element.multiple) {
      for (const option of element.options) option.selected = fields.some(([n, v]) => n === element.name && v === option.value);
      continue;
    }
    const value = fields.find(([n]) => n === element.name)?.[1];
    if (value !== undefined) element.value = value;
  }
}
