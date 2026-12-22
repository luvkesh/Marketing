"use client";

import { unstable_rethrow } from "next/navigation";
import { type FormEvent, type RefObject, useActionState, useEffect, useState, useSyncExternalStore, useTransition } from "react";

import { fieldsOf } from "./form-fields";

import { isStaleBuildError, reloadOnce, UPDATED_RELOAD_YOURSELF, UPDATED_RELOADING } from "./recovery";

/**
 * `useActionState` for forms that are not ActionForm (the sign-in screens, the first-business
 * form): when the page is from an earlier version of the app ("Failed to find Server Action"),
 * it reloads into the new one and puts back what was typed, instead of the error screen.
 */

const KEPT_KEY = "mos.kept-form";
/** What was typed is put back only this long after the reload. */
export const KEPT_MAX_MS = 10 * 60_000;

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

/** A kept form, when it is for this page and fresh. */
export function keptFor(raw: string | null, path: string, now: number): KeptForm | null {
  if (!raw) return null;
  try {
    const kept = JSON.parse(raw) as KeptForm;
    if (kept.path !== path || now - kept.at > KEPT_MAX_MS || now < kept.at - 60_000) return null;
    return kept;
  } catch {
    return null;
  }
}

// Read once per page load, then taken out of storage, so it is put back only once.
let loaded = false;
let current: KeptForm | null = null;

function readKept(): KeptForm | null {
  if (loaded) return current;
  loaded = true;
  try {
    current = keptFor(window.sessionStorage.getItem(KEPT_KEY), window.location.pathname, Date.now());
    window.sessionStorage.removeItem(KEPT_KEY);
  } catch {
    current = null;
  }
  return current;
}

const noSubscribe = () => () => undefined;

function forget(): void {
  current = null;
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
  const kept = useSyncExternalStore(noSubscribe, readKept, () => null);
  // A press before the page is ready: the server answers with this form's result.
  const [posted, postedAction] = useActionState<S, FormData>(action, initial as Awaited<S>);
  const [submitted, setSubmitted] = useState(false);
  const [sent, formAction, pending] = useActionState<S, FormData>(async (prev: S, data: FormData): Promise<S> => {
    forget();
    try {
      return await action(prev, data);
    } catch (error) {
      unstable_rethrow(error);
      if (!isStaleBuildError(error)) throw error;
      const element = form?.current;
      if (element) {
        const entry: KeptForm = { path: window.location.pathname, fields: typedText(element), at: Date.now() };
        try {
          window.sessionStorage.setItem(KEPT_KEY, JSON.stringify(entry));
        } catch {
          // Storage refused: the page still reloads, only the typing is lost.
        }
      }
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
