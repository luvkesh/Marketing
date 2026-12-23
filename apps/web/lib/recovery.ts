/**
 * Getting a page back after something small failed: a read that did not answer, a page left
 * open across an app update. Shared by the error screens and every client component that
 * calls a server action itself (ActionForm has its own copy of the same rule).
 */
import { unstable_isUnrecognizedActionError, unstable_rethrow } from "next/navigation";

import type { FormState } from "./form";
import { isOldPageError } from "./form-resume";

/** Said when a page's code or its save button belongs to an earlier version of the app. */
export const UPDATED_RELOADING = "The app was just updated. Reloading the page…";
/** Said instead when the page already reloaded itself just now (so it does not loop). */
export const UPDATED_RELOAD_YOURSELF = "The app was just updated. Reload the page in your browser, then try again.";

/**
 * Whether an error means this tab runs an earlier version of the app than the server: a
 * server action the server no longer has ("Failed to find Server Action"), or a code file
 * of the page that is gone (ChunkLoadError after a deploy). Only a full reload helps then;
 * retrying in place fails the same way.
 */
export function isStaleBuildError(error: unknown): boolean {
  if (isOldPageError(error) || unstable_isUnrecognizedActionError(error)) return true;
  if (!(error instanceof Error)) return false;
  if (error.name === "ChunkLoadError") return true;
  return /Loading (CSS )?chunk [\w-]+ failed|Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i.test(
    error.message,
  );
}

/** A reload for the same address at most this often, so a broken build cannot loop. */
export const RELOAD_GUARD_MS = 30_000;
/** A short-lived cookie holding the address and time of the tab's last reload (no browser storage). */
const RELOAD_COOKIE = "mos_reloaded";

/** Whether to reload now, given when (and where) this tab last reloaded itself. */
export function mayReload(last: { path: string; at: number } | null, path: string, now: number): boolean {
  return !last || last.path !== path || now - last.at > RELOAD_GUARD_MS || now < last.at;
}

function lastReload(): { path: string; at: number } | null {
  try {
    const raw = document.cookie
      .split("; ")
      .find((c) => c.startsWith(`${RELOAD_COOKIE}=`))
      ?.slice(RELOAD_COOKIE.length + 1);
    return raw ? (JSON.parse(decodeURIComponent(raw)) as { path: string; at: number }) : null;
  } catch {
    return null;
  }
}

function here(): string {
  return window.location.pathname + window.location.search;
}

/** Whether `reloadOnce()` would reload now (it did not just do so for this address). */
export function canReloadNow(): boolean {
  return mayReload(lastReload(), here(), Date.now());
}

/**
 * Reloads the page into the new version of the app, once per address in a short while.
 * Returns false (and does nothing) when it already did so just now: then the page shows
 * its message instead of reloading again and again.
 */
export function reloadOnce(): boolean {
  const path = here();
  const now = Date.now();
  if (!mayReload(lastReload(), path, now)) return false;
  try {
    const value = encodeURIComponent(JSON.stringify({ path, at: now }));
    document.cookie = `${RELOAD_COOKIE}=${value}; path=/; max-age=${RELOAD_GUARD_MS / 1000}; samesite=lax`;
  } catch {
    // Cookies refused: reload anyway; the guard is only a safety net.
  }
  window.location.reload();
  return true;
}

/** Said when a save did not reach the server at all (offline, or the connection dropped). */
export const NOT_REACHED = "That did not reach the server, so nothing changed. Check your connection and try again.";

/**
 * Calls a server action from a client component (outside ActionForm). When the tab runs an
 * earlier version of the app the page reloads into the new one and `onStale` gets a plain
 * message; other errors are thrown as before. Next.js's own redirects go through.
 */
export async function callAction<T>(run: () => Promise<T>, onStale?: (message: string) => void): Promise<T | undefined> {
  try {
    return await run();
  } catch (error) {
    unstable_rethrow(error);
    if (isStaleBuildError(error)) {
      const reloading = reloadOnce();
      onStale?.(reloading ? UPDATED_RELOADING : UPDATED_RELOAD_YOURSELF);
      return undefined;
    }
    throw error;
  }
}

/**
 * The same for an action that answers with a FormState: any failure becomes a message next
 * to the control instead of the page's error screen.
 */
export async function callFormAction(run: () => Promise<FormState>, stale = UPDATED_RELOADING): Promise<FormState> {
  try {
    let said = stale;
    const result = await callAction(run, (message) => {
      if (message !== UPDATED_RELOADING) said = message;
    });
    return result ?? { error: said };
  } catch (error) {
    unstable_rethrow(error);
    return { error: NOT_REACHED };
  }
}

/**
 * For a caller that already catches its errors: the plain message when the error means the
 * page is from an earlier version of the app (and the page reloads, unless `reload` is false,
 * for a page where a reload would lose something), or null for any other error.
 */
export function staleMessage(error: unknown, reload = true): string | null {
  if (!isStaleBuildError(error)) return null;
  if (reload && reloadOnce()) return UPDATED_RELOADING;
  return UPDATED_RELOAD_YOURSELF;
}

/**
 * Wraps an action for `useActionState` so a page left open across an app update reloads (with
 * a message) instead of failing to the error screen. Other errors are thrown as before.
 */
export function resilient<S extends { error?: string }, P>(action: (state: S, payload: P) => Promise<S>) {
  return async (state: S, payload: P): Promise<S> => {
    try {
      return await action(state, payload);
    } catch (error) {
      unstable_rethrow(error);
      const message = staleMessage(error);
      if (message === null) throw error;
      return { ...state, error: message };
    }
  };
}

/**
 * The words under an error screen's title. The reference is the server's tag for the error
 * (Next.js's digest), worth sending to support so they can find it in the logs.
 */
export function errorWords(error: { digest?: string }): { lead: string; reference: string | null } {
  return {
    lead: "This part of the app could not be shown just now. It is often brief: try again in a moment. Nothing you saved is lost.",
    reference: error.digest ? `If it keeps happening, tell support this reference so they can find what went wrong: ${error.digest}` : null,
  };
}
