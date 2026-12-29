"use client";

import { Button, InlineAlert, StepBar } from "@mos/ui";
import { usePathname, useSearchParams } from "next/navigation";
import { useActionState, useEffect, useRef, useState, useTransition, type ReactNode } from "react";

import { scrollBehavior } from "@/lib/focus";
import { MAYBE_SAVED, type FormState } from "@/lib/form";
import { FORM_SAVED_EVENT, fieldsOf, ownFields } from "@/lib/form-fields";
import { putBackAll, type Restorable } from "@/lib/form-put-back";
import { twinFinder, unsavedGuard, type TwinFinder } from "@/lib/form-twins";
import { forgetForRefresh, keepForRefresh, keepTyped, onArrival, recoverFrom, somethingKept, takeTyped } from "@/lib/form-recover";
import {
  NOT_KEPT,
  REFRESH_KEEP_MS,
  RESTORE_EVENT,
  brokenSaveMessage,
  formIdentity,
  pickedFields,
  restoredNote,
  typedFields,
  wasReloaded,
  type ResumeEntry,
  type ResumeReason,
} from "@/lib/form-resume";
import { STEP_UP_DID_NOT_COUNT, stepUpHref } from "@/lib/step-up";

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
 *
 * A save never loses what was typed (rough-conditions hunt, 2026-12-22): a dropped connection
 * or any other failure on the way keeps the form and says the save may have gone through (check
 * before pressing again); an ended sign-in keeps the fields, signs in again and puts them back;
 * a press while one is on its way is not sent again; and leaving the page with typed words
 * not yet saved asks first (`beforeunload`).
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
  // Only a button, no fields of its own (see `lone` below).
  const bare = !children && !bar && !also && className === undefined;
  const [restored, setRestored] = useState<{ reason: ResumeReason; note: string | null } | null>(null);
  const mark = `${submitLabel}|${resumeKey ?? id ?? ""}`;
  // Whether a save can go on to "Confirm it's you" and come back to this very form.
  const [alike, setAlike] = useState(false);
  // Saved again by itself after confirming: if the API still asks, the link is shown instead
  // of going round again.
  const [confirmedOnce, setConfirmedOnce] = useState(false);
  // What came back (if anything) has been put in the form: only then may a save leave the page.
  const ready = useRef(false);
  // The hidden fields as the server rendered them. Pickers change theirs later (places, a
  // currency), so the form is told apart by these, not by the values at the time of the save.
  const serverHidden = useRef<[string, string][] | null>(null);
  // A save on its way: a second press (or a script's click) is not sent again.
  const inFlight = useRef(false);
  // What the form held when it showed or last saved, to tell typed words not yet saved.
  const baseline = useRef<string | null>(null);
  // The same, without choices (radio buttons, lists), which the address may put back.
  const baselineWords = useRef<string | null>(null);
  const dirty = useRef(false);
  // The page is leaving on purpose (reload, sign in): no "Leave the page?" question.
  const leaving = useRef(false);
  const identityOf = (form: HTMLFormElement) => formIdentity(mark, serverHidden.current ?? hiddenOf(form));
  /** What was typed, as it is now, to keep while the page is left (read at once: the page may change). */
  const entryOf = (reason: ResumeReason): ResumeEntry | null => {
    const form = ref.current;
    if (!form) return null;
    const hidden = hiddenOf(form);
    const picked = pickedFields(serverHidden.current ?? hidden, hidden);
    const files = [...form.querySelectorAll<HTMLInputElement>('input[type="file"]')].some((i) => (i.files?.length ?? 0) > 0);
    return {
      reason,
      path: pathname,
      identity: identityOf(form),
      fields: typedFields(ownFields(new FormData(form)).entries(), new Set(hidden.map(([n]) => n))),
      ...(picked.length ? { picked } : {}),
      ...(files ? { files: true } : {}),
      ...(lastSubmitter.current ? { submitter: lastSubmitter.current } : {}),
      at: Date.now(),
    };
  };
  /**
   * Has the web server keep what was typed (sealed cookies, never the browser's storage), to
   * put back after the page is left and opened again. True only when it was kept: a form too
   * long to keep stays on the page instead of leaving.
   */
  const send = keepTyped;
  // Unsaved words kept for a Refresh (lib/form-resume.ts `refresh`): a moment after the last
  // key, and at once when the page is left before that moment.
  const refreshTimer = useRef<number | null>(null);
  const keptForRefresh = useRef(false);
  const stopRefreshKeep = () => {
    if (refreshTimer.current !== null) window.clearTimeout(refreshTimer.current);
    refreshTimer.current = null;
  };
  const refreshEntry = (): ResumeEntry | null => {
    const form = ref.current;
    const entry = entryOf("refresh");
    if (!form || !entry) return null;
    // Never a password or a sign-in code, even sealed.
    const secret = new Set(
      [...form.querySelectorAll<HTMLInputElement>('input[type="password"], input[autocomplete="one-time-code"]')].map((i) => i.name),
    );
    return { ...entry, fields: entry.fields.filter(([n]) => !secret.has(n)), submitter: undefined };
  };
  const keepNowForRefresh = (keepalive: boolean) => {
    stopRefreshKeep();
    if (leaving.current || !dirty.current) return;
    keptForRefresh.current = true;
    void keepForRefresh(refreshEntry(), keepalive);
  };
  const forgetRefreshKeep = () => {
    stopRefreshKeep();
    const form = ref.current;
    if (!keptForRefresh.current || !form) return;
    keptForRefresh.current = false;
    void forgetForRefresh(pathname, identityOf(form));
  };
  const leave = (go: () => void) => {
    leaving.current = true;
    stopRefreshKeep();
    go();
  };
  // A press before the page was ready: the server answered with this form's result.
  const [posted, postedAction] = useActionState(action, {});
  const postedNow = useRef(posted);
  const [submitted, setSubmitted] = useState(false);
  const [sent, formAction, pending] = useActionState(async (prev: FormState, data: FormData): Promise<FormState> => {
    try {
      return await action(prev, data);
    } catch (error) {
      // A new version of the app went live while this page was open (its save is gone from
      // the server), or the sign-in ended: keep what was typed, reload or sign in again with
      // the whole page, and put it back here (lib/form-recover.ts, shared with the Studio box).
      const said = await recoverFrom(error, { entryOf, here, leaving: () => (leaving.current = true) });
      if (said !== null) return { error: said };
      // The connection dropped, or the answer broke on the way: the form and what was typed
      // stay, and nobody can tell whether it was saved.
      return { error: MAYBE_SAVED[brokenSaveMessage(error, navigator.onLine)] };
    } finally {
      inFlight.current = false;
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
    // Saved: what the form holds now is no longer unsaved.
    if (state.ok && ref.current) {
      baseline.current = snapshot(ref.current);
      dirty.current = false;
      // Tell the page's other listeners (the setup's UnsavedGuard) that this form saved in place.
      ref.current.dispatchEvent(new Event(FORM_SAVED_EVENT, { bubbles: true }));
    }
    // Not saved: what is still typed is kept for a Refresh again (a press forgot it).
    if (state.error && dirty.current) keepNowForRefresh(false);
    // `keepNowForRefresh` reads refs only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, resetOnSuccess]);
  // Typed words not yet saved: leaving the page (Refresh, closing it, another address) asks first.
  // One listener for the whole page, however many forms it has (`unsavedGuard`).
  useEffect(() => guardUnsaved()(() => dirty.current && !leaving.current), []);
  const changed = () => {
    const form = ref.current;
    if (!form || baseline.current === null) return;
    dirty.current = snapshot(form) !== baseline.current;
    // Not while a kept form may still be on its way back (it would be overwritten).
    if (!ready.current) return;
    if (!dirty.current) {
      forgetRefreshKeep();
      return;
    }
    stopRefreshKeep();
    refreshTimer.current = window.setTimeout(() => keepNowForRefresh(false), REFRESH_KEEP_MS);
  };
  // Refresh pressed right after typing, before the moment passed: keep the words on the way out.
  useEffect(() => {
    const out = () => {
      if (refreshTimer.current !== null) keepNowForRefresh(true);
    };
    window.addEventListener("pagehide", out);
    return () => {
      window.removeEventListener("pagehide", out);
      stopRefreshKeep();
    };
    // The handlers read refs only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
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
  const [notKept, setNotKept] = useState(false);
  // Read by `goStepUp`, which also runs once what was typed is back (the mount effect).
  const stepUpNow = useRef<string | null>(null);
  const confirmed = useRef(false);
  const goStepUp = () => {
    const form = ref.current;
    const to = stepUpNow.current;
    if (!ready.current || !to || confirmed.current || !form || twins().twinCount(form) > 0) return;
    confirmed.current = true;
    void send(entryOf("step_up")).then((kept) => {
      if (kept) leave(() => window.location.assign(to));
      else setNotKept(true);
    });
  };
  useEffect(() => {
    stepUpNow.current = stepUpTo;
    confirmed.current = confirmed.current || confirmedOnce;
    goStepUp();
    // `goStepUp` reads the form as it is now; it is not a dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stepUpTo, confirmedOnce]);
  // Back on the page after confirming, signing in or an update, or after a press made before the
  // page was ready: put back what was typed.
  useEffect(() => {
    const form = ref.current;
    if (!form) return;
    serverHidden.current = hiddenOf(form);
    twins().remember(form, identityOf(form));
    baseline.current = snapshot(form);
    baselineWords.current = wordsOf(form);
    if (twins().twinCount(form) > 0) {
      // Another form here looks the same: never guess which one to save again.
      setAlike(true);
      ready.current = true;
      return;
    }
    // Only the flag is readable here; the fields come back from the web server, once. Only a
    // form that showed as the page arrived takes them: one opened later from a button (a form
    // in a closed sheet) is not the form the person was using, so it starts empty (r6-01).
    if (!somethingKept() || !onArrival()) {
      ready.current = true;
      goStepUp();
      return;
    }
    void takeTyped(pathname, identityOf(form), wasReloaded())
      .then(async (entry) => {
        // A press before the page was ready that saved: the form starts empty, as it should.
        const early = entry?.reason === "early";
        const refused = Boolean(postedNow.current.error || postedNow.current.stepUp);
        if (!entry || !form.isConnected || (early && !refused)) return;
        // Typed into while the kept form was on its way: what is typed now wins (r6-01).
        // A choice put back from the address (components/page-place.tsx) is not typing.
        if (wordsOf(form) !== baselineWords.current) return;
        // Changing a field can show more (BrandAccess's brand tiles): wait for them, then fill them too.
        await putBackAll(() => form.elements as unknown as Iterable<Restorable>, entry.fields, undefined, () => snapshot(form));
        if (!form.isConnected) return;
        const unpicked = restorePicks(form, entry.picked ?? []);
        dirty.current = snapshot(form) !== baseline.current;
        showForm(form);
        const files = entry.files === true;
        if (entry.reason === "step_up") {
          confirmed.current = true;
          setConfirmedOnce(true);
          const button = entry.submitter
            ? [...form.querySelectorAll("button")].find((b) => b.name === entry.submitter![0] && b.value === entry.submitter![1])
            : undefined;
          // A field the browser must check first (one left empty) would stop the save without
          // a word: it says what is missing, and the note says to press again.
          if (!files && !unpicked && form.checkValidity()) {
            form.requestSubmit(button ?? null);
            return;
          }
          form.reportValidity();
          setRestored({ reason: "step_up", note: restoredNote("step_up", { files, unpicked }) });
          return;
        }
        // Kept again, so a second Refresh still finds them.
        if (entry.reason === "refresh") keepNowForRefresh(false);
        setRestored({ reason: entry.reason, note: restoredNote(entry.reason, { files, unpicked, lone: bare }) });
      })
      .finally(() => {
        ready.current = true;
        goStepUp();
      });
    // Once, when the form first shows.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // A form that is only a button (Pause, Check now) sits in a row with other things: its result
  // goes beside the button as one short line, so the row keeps its shape.
  const lone = bare && !state.stepUp && !state.reveal && !state.details?.length;
  return (
    <form
      id={id}
      ref={ref}
      data-action-form={mark}
      action={postedAction}
      onInput={changed}
      onChange={changed}
      onSubmit={(event) => {
        event.preventDefault();
        // One save at a time: a second press, or a script clicking three times, sends nothing more.
        if (inFlight.current) return;
        inFlight.current = true;
        // The button pressed adds its own name and value (one of `also`).
        const submitter = (event.nativeEvent as SubmitEvent).submitter;
        const button = submitter instanceof HTMLButtonElement ? submitter : null;
        lastSubmitter.current = button?.name ? [button.name, button.value] : undefined;
        setRestored(null);
        setSubmitted(true);
        // On its way to be saved: a Refresh after this must not bring the words back, even when
        // the save leaves for another page. Kept again if it fails.
        forgetRefreshKeep();
        const data = fieldsOf(event.currentTarget, button);
        startTransition(() => formAction(data));
      }}
      className={className ?? (lone ? "flex flex-wrap items-center gap-x-3 gap-y-1" : "flex flex-col gap-4")}
    >
      {lone ? (
        <>
          <Button type="submit" variant={variant} size={size} aria-disabled={pending || undefined} className={wrap} aria-label={pending ? undefined : submitAriaLabel}>
            {pending ? pendingLabel : submitLabel}
          </Button>
          {state.error ? <InlineAlert compact tone="danger" title={state.error} /> : null}
          {state.ok ? <InlineAlert compact tone="success" title={state.ok} /> : null}
          {restored?.note && !state.error && !state.ok ? <InlineAlert compact tone="info" title={restored.note} /> : null}
        </>
      ) : (
        <>
          {children}
          {restored?.note && !state.error && !state.ok ? (
            <div data-restored-note>
              <InlineAlert tone="info" title={restored.note} />
            </div>
          ) : null}
          {stepUpTo && !confirmedOnce && notKept ? (
            <InlineAlert tone="warning" title={NOT_KEPT.step_up}>
              <a className="font-medium underline" href={stepUpTo}>
                Confirm it&apos;s you
              </a>
            </InlineAlert>
          ) : stepUpTo && !confirmedOnce ? (
            <InlineAlert tone="warning" title="Taking you to confirm it's you. You come back here and it saves.">
              <a className="font-medium underline" href={stepUpTo}>
                Confirm it&apos;s you
              </a>
            </InlineAlert>
          ) : state.stepUp ? (
            <InlineAlert
              tone="warning"
              title={
                confirmedOnce
                  ? STEP_UP_DID_NOT_COUNT
                  : (state.error ?? "Confirm it's you")
              }
            >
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
              <Button type="submit" variant={variant} size={size} aria-disabled={pending || undefined} className={wrap} aria-label={pending ? undefined : submitAriaLabel}>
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
                  <Button key={b.value} type="submit" name={b.name} value={b.value} variant={b.variant ?? "secondary"} aria-disabled={pending || undefined}>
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

let pageTwins: TwinFinder<HTMLFormElement> | null = null;
/**
 * Other forms on the page with the same button and hidden fields, as the server rendered them:
 * each form's identity is worked out once, and the forms are counted once for all the forms that
 * show together, not once per form (t4: 600 forms froze a slow phone for seconds).
 */
function twins(): TwinFinder<HTMLFormElement> {
  pageTwins ??= twinFinder(
    () => document.querySelectorAll<HTMLFormElement>("form[data-action-form]"),
    (f) => formIdentity(f.dataset.actionForm ?? "", hiddenOf(f)),
  );
  return pageTwins;
}

let pageGuard: ReturnType<typeof unsavedGuard> | null = null;
function guardUnsaved(): ReturnType<typeof unsavedGuard> {
  pageGuard ??= unsavedGuard(window);
  return pageGuard;
}

/** The form's own fields as they are now, to tell whether something typed is not saved yet. */
function snapshot(form: HTMLFormElement): string {
  const hidden = new Set(hiddenOf(form).map(([n]) => n));
  return JSON.stringify(typedFields(ownFields(new FormData(form)).entries(), hidden));
}

/** The form's typed fields only, without its choices (radio buttons, lists to pick from). */
function wordsOf(form: HTMLFormElement): string {
  const choices = new Set(
    [...form.querySelectorAll<HTMLInputElement | HTMLSelectElement>('input[type="radio"], select')].map((f) => f.name),
  );
  const hidden = new Set(hiddenOf(form).map(([n]) => n));
  return JSON.stringify(typedFields(ownFields(new FormData(form)).entries(), hidden).filter(([n]) => !choices.has(n)));
}

/**
 * Hands each kept pick back to the picker that owns its hidden field (`RESTORE_EVENT`). True
 * when one did not come back (a picker that does not listen yet), so the person picks again.
 */
function restorePicks(form: HTMLFormElement, picked: readonly [string, string][]): boolean {
  const byName = new Map<string, string[]>();
  for (const [n, v] of picked) byName.set(n, [...(byName.get(n) ?? []), v]);
  let missed = false;
  for (const [name, values] of byName) {
    const input = [...form.querySelectorAll<HTMLInputElement>('input[type="hidden"]')].find((i) => i.name === name);
    if (!input) {
      missed = true;
      continue;
    }
    // A picker that listens says so on its field (`data-restores`).
    if (input.dataset.restores !== "1") missed = true;
    else input.dispatchEvent(new CustomEvent(RESTORE_EVENT, { detail: values }));
  }
  return missed;
}

/**
 * Opens what hides the form (a closed "More options", a collapsed panel) and brings it into
 * view, so the note that says to press again is seen, not left in a closed panel (t3-3).
 */
function showForm(form: HTMLFormElement): void {
  for (let el: HTMLElement | null = form; el; el = el.parentElement) {
    if (el instanceof HTMLDetailsElement && !el.open) el.open = true;
    if (el.hidden && el.id) {
      const trigger = document.querySelector<HTMLElement>(`[aria-controls="${CSS.escape(el.id)}"][aria-expanded="false"]`);
      trigger?.click();
    }
  }
  // After the panel has opened.
  window.requestAnimationFrame(() => form.scrollIntoView({ block: "center", behavior: scrollBehavior() }));
}

/** The fields the server filled in, which tell this form apart from others on the page. */
function hiddenOf(form: HTMLFormElement): [string, string][] {
  // React's own fields ($ACTION…) name the build's action ids, which change with an update.
  return [...form.querySelectorAll<HTMLInputElement>('input[type="hidden"][name]')]
    .filter((i) => !i.name.startsWith("$ACTION"))
    .map((i) => [i.name, i.value]);
}
