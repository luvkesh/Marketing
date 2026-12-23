"use client";

import { unstable_rethrow } from "next/navigation";
import { type FormEvent, type RefObject, useActionState, useEffect, useState, useTransition } from "react";

import { fieldsOf } from "./form-fields";
import {
  belongsHere,
  parseEntry,
  RESUME_FLAG,
  RESUME_MAX_AGE_MS,
  RESUME_PATH,
  type ResumeEntry,
} from "./form-resume";

import { isStaleBuildError, reloadOnce, UPDATED_RELOAD_YOURSELF, UPDATED_RELOADING } from "./recovery";

/**
 * `useActionState` for forms that are not ActionForm (the sign-in screens, the first-business
 * form): when the page is from an earlier version of the app ("Failed to find Server Action"),
 * it reloads into the new one and puts back what was typed, instead of the error screen.
 */

/**
 * What was typed is kept by the web server (sealed httpOnly cookies at `/form-resume`, as
 * ActionForm does), never in the browser's storage. These forms share one identity per page.
 */
export const KEPT_IDENTITY = "resilient";
/** What was typed is put back only this long after the reload. */
export const KEPT_MAX_MS = RESUME_MAX_AGE_MS;

export interface KeptForm {
  path: string;
  fields: Record<string, string>;
  at: number;
}

/** The text a person typed in a form, without hidden fields, passwords or files. */
export function typedText(form: HTMLFormElement): Record<string, string> {
  const fields: Record<string, string> = {};
  for (const element of Array.from(form.elements)) {
    if (!(element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) || !element.name) continue;
    const type = element instanceof HTMLInputElement ? element.type : "textarea";
    if (["hidden", "password", "file", "submit", "button", "checkbox", "radio"].includes(type)) continue;
    if (element.value) fields[element.name] = element.value;
  }
  return fields;
}

/** The form the web server kept, when it is for this page and fresh. */
export function keptFor(entry: ResumeEntry | null, path: string, now: number): KeptForm | null {
  if (!entry || !belongsHere(entry, path, KEPT_IDENTITY, now)) return null;
  return { path: entry.path, fields: Object.fromEntries(entry.fields), at: entry.at };
}

/** Asks the web server to keep what was typed; false when it could not. */
async function keep(form: HTMLFormElement): Promise<boolean> {
  const entry: ResumeEntry = {
    reason: "update",
    path: window.location.pathname,
    identity: KEPT_IDENTITY,
    fields: Object.entries(typedText(form)),
    at: Date.now(),
  };
  try {
    const r = await fetch(RESUME_PATH, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ keep: entry }),
    });
    return r.ok && ((await r.json()) as { kept?: boolean }).kept === true;
  } catch {
    return false;
  }
}

/** Takes back (once) what the web server kept for this page, when its flag says there is any. */
async function take(): Promise<KeptForm | null> {
  if (!document.cookie.split("; ").some((c) => c === `${RESUME_FLAG}=1`)) return null;
  try {
    const path = window.location.pathname;
    const r = await fetch(RESUME_PATH, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ take: { path, identity: KEPT_IDENTITY } }),
    });
    if (!r.ok) return null;
    const { entry } = (await r.json()) as { entry: unknown };
    return keptFor(parseEntry(entry), path, Date.now());
  } catch {
    return null;
  }
}

export interface ResilientForm<S> {
  state: S;
  pending: boolean;
  /** The form was put back after a reload for an app update. */
  resumed: boolean;
  /**
   * Spread on the `<form>`: `action` answers a press made before the page is ready (the
   * browser posts the form itself); `onSubmit` handles every press after that.
   */
  formProps: {
    action: string | ((data: FormData) => void | Promise<void>);
    onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  };
}

/**
 * `form` lets it keep (and put back) what was typed. `progressive` is the server action
 * itself for a form whose action takes only the form data (it then also answers early presses).
 */
export function useResilientAction<S extends { error?: string }>(
  action: (state: S, data: FormData) => Promise<S>,
  initial: S,
  form?: RefObject<HTMLFormElement | null>,
  progressive?: (data: FormData) => Promise<void>,
): ResilientForm<S> {
  const [kept, setKept] = useState<KeptForm | null>(null);
  useEffect(() => {
    let live = true;
    void take().then((found) => {
      if (live && found) setKept(found);
    });
    return () => {
      live = false;
    };
  }, []);
  // A press before the page is ready: the server answers with this form's result.
  const [posted, postedAction] = useActionState<S, FormData>(action, initial as Awaited<S>);
  const [submitted, setSubmitted] = useState(false);
  const [sent, formAction, pending] = useActionState<S, FormData>(async (prev: S, data: FormData): Promise<S> => {
    try {
      return await action(prev, data);
    } catch (error) {
      unstable_rethrow(error);
      if (!isStaleBuildError(error)) throw error;
      const element = form?.current;
      // When the typing could not be kept, the page stays and says to reload by hand.
      const kept = element ? await keep(element) : true;
      if (!kept) return { ...prev, error: UPDATED_RELOAD_YOURSELF };
      return { ...prev, error: reloadOnce() ? UPDATED_RELOADING : UPDATED_RELOAD_YOURSELF };
    }
  }, initial as Awaited<S>);
  const [, startTransition] = useTransition();
  // Back after the reload: put the typed text back into the form.
  useEffect(() => {
    const element = form?.current;
    if (!kept || !element) return;
    for (const [name, value] of Object.entries(kept.fields)) {
      const field = element.elements.namedItem(name);
      if ((field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) && !field.value) field.value = value;
    }
  }, [kept, form]);
  const state = submitted ? sent : posted;
  return {
    state,
    pending,
    resumed: kept !== null && !submitted,
    formProps: {
      action: progressive ?? postedAction,
      onSubmit: (event) => {
        event.preventDefault();
        // The button pressed adds its own name and value (Continue, Back…).
        const submitter = (event.nativeEvent as SubmitEvent).submitter;
        const data = fieldsOf(event.currentTarget, submitter);
        setSubmitted(true);
        startTransition(() => formAction(data));
      },
    },
  };
}

/** Shown above a form that was put back after the app updated. */
export const RESUMED_AFTER_UPDATE = "The app was just updated, so the page reloaded. What you typed is back: press the button again.";
