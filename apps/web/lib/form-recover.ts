/**
 * What a form does when its save could not go through for a reason the person can get past
 * without losing what they typed (rough-conditions hunt, 2026-12-22):
 *
 * - the sign-in ended: keep what was typed with the web server, sign in again with the whole
 *   page (the sign-in screen cannot be shown inside this one), and come back to put it back;
 * - a new version of the app went live: keep what was typed, reload into the new version and
 *   put it back.
 *
 * ActionForm and the forms that call their server action by hand (the Studio box, the photo
 * shoot, a post from a picture) share it, so the two cannot drift apart again (r6-03).
 */
import { unstable_isUnrecognizedActionError } from "next/navigation";
import { useEffect, useMemo, useRef } from "react";

import {
  NOT_KEPT,
  REFRESH_KEEP_MS,
  RESUME_FLAG,
  RESUME_PATH,
  isNavigationError,
  isOldPageError,
  isSignInAgain,
  parseEntry,
  redirectTarget,
  signInHere,
  type ResumeEntry,
  type ResumeReason,
} from "./form-resume";
import { arrivedAt } from "./page-arrival";

/** Said while the page reloads into the new version, with what was typed kept. */
export const UPDATED_RELOADING_KEPT = "The app was just updated. Reloading the page…";
/** Said while the page goes to sign in again, with what was typed kept. */
export const SIGN_IN_AGAIN = "Your sign-in ended. Taking you to sign in again…";

/**
 * A kept form is put back only into a form that showed as the page arrived (a sign-in, a
 * confirmation or an update reload brings the whole page back), not into one opened later
 * from a button, such as a form in a closed sheet (r6-01).
 */
export const ARRIVAL_MS = 20_000;

/**
 * Ms since the page was there: loaded to its end, and its scripts running. 0 until both. Not
 * since the document started: a page that itself needs longer than ARRIVAL_MS (a slow phone, a
 * busy server) still has to give the form back, or a save that went to "Confirm it's you" is
 * dropped without a word. The load event alone is not enough: the app's scripts do not hold it up.
 */
export function sinceArrival(
  clock: Pick<Performance, "now" | "getEntriesByType"> | undefined = globalThis.performance,
  arrived: number | null = arrivedAt(),
): number {
  const page = clock?.getEntriesByType?.("navigation")[0] as PerformanceNavigationTiming | undefined;
  if (!clock || !page?.loadEventEnd || arrived === null) return 0;
  return clock.now() - Math.max(page.loadEventEnd, arrived);
}

/** Whether the page arrived just now (ms since it was there, see `sinceArrival`). */
export function onArrival(sinceThere: number = sinceArrival()): boolean {
  return sinceThere <= ARRIVAL_MS;
}

let before: Promise<unknown> = Promise.resolve();

/**
 * One change to what is kept at a time, in the order they were asked. The answer is what sets
 * the cookies, so with two on their way at once the slower answer won: words kept for a Refresh
 * could take the place of the save going to "Confirm it's you", which was then dropped without
 * a word (30 Dec 2026, data-export.spec).
 */
function inTurn(send: () => Promise<Response>): Promise<Response> {
  const mine = before.then(send);
  before = mine.catch(() => undefined);
  return mine;
}

/** Has the web server keep what was typed (sealed cookies, never the browser's storage); true when kept. */
export async function keepTyped(entry: ResumeEntry | null): Promise<boolean> {
  if (!entry) return false;
  try {
    const r = await inTurn(() =>
      fetch(RESUME_PATH, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ keep: entry }),
      }),
    );
    return r.ok && ((await r.json()) as { kept?: boolean }).kept === true;
  } catch {
    return false;
  }
}

/**
 * Keeps unsaved words for a Refresh (reason `refresh`). `keepalive` lets it finish while the
 * page is being left (pressed Refresh right after typing).
 */
export async function keepForRefresh(entry: ResumeEntry | null, keepalive = false): Promise<boolean> {
  if (!entry) return false;
  const send = () =>
    fetch(RESUME_PATH, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ keep: entry }),
      keepalive,
    });
  try {
    // On the way out there is no later to wait for.
    const r = await (keepalive ? send() : inTurn(send));
    return r.ok;
  } catch {
    return false;
  }
}

/** Forgets words kept for a Refresh of this form, once they are saved or typed away. */
export async function forgetForRefresh(path: string, identity: string): Promise<void> {
  try {
    await inTurn(() =>
      fetch(RESUME_PATH, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ forget: { path, identity } }),
      }),
    );
  } catch {
    // Kept words go by themselves after ten minutes and come back only on a Refresh.
  }
}

/** Whether the web server says (by its readable flag) that a form is waiting to come back. */
export function somethingKept(): boolean {
  return typeof document !== "undefined" && document.cookie.split("; ").some((c) => c === `${RESUME_FLAG}=1`);
}

/** Takes back (once) what the web server kept for this form on this page. */
export async function takeTyped(path: string, identity: string, reloaded = false): Promise<ResumeEntry | null> {
  try {
    const r = await fetch(RESUME_PATH, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ take: { path, identity, reloaded } }),
    });
    if (!r.ok) return null;
    const { entry } = (await r.json()) as { entry: unknown };
    return parseEntry(entry);
  } catch {
    return null;
  }
}

export interface Recovery {
  /** What was typed, as it is now (read at once: the page may change). */
  entryOf: (reason: ResumeReason) => ResumeEntry | null;
  /** The page with the form, query included: signing in again comes back here. */
  here: string;
  /** Called just before the page is left on purpose (no "Leave the page?" question then). */
  leaving?: () => void;
  /** How to leave; the browser's own by default (tests pass their own). */
  go?: { reload: () => void; assign: (to: string) => void };
}

/**
 * After a server action called from the page threw: the message to show when it was an ended
 * sign-in or an app update (the page is then left, with what was typed kept), or null for any
 * other failure, which the caller words itself. Next.js's other navigations are thrown on.
 */
export async function recoverFrom(error: unknown, { entryOf, here, leaving, go }: Recovery): Promise<string | null> {
  const browser = go ?? { reload: () => window.location.reload(), assign: (to: string) => window.location.assign(to) };
  if (unstable_isUnrecognizedActionError(error) || isOldPageError(error)) {
    // Too long to keep: the page stays, and says how not to lose it.
    if (!(await keepTyped(entryOf("update")))) return NOT_KEPT.update;
    leaving?.();
    browser.reload();
    return UPDATED_RELOADING_KEPT;
  }
  const target = redirectTarget(error);
  if (isSignInAgain(target)) {
    // Next has started its own move to the sign-in route inside this page, which cannot show
    // it: the whole page goes there instead, coming back to this very page.
    await keepTyped(entryOf("sign_in"));
    leaving?.();
    browser.assign(signInHere(target, here));
    return SIGN_IN_AGAIN;
  }
  if (isNavigationError(error)) throw error;
  return null;
}

/**
 * Asks before the page is closed or reloaded while `unsaved()` says something typed is not
 * saved yet, unless `leaving` says the page is being left on purpose.
 */
export function useLeaveWarning(unsaved: () => boolean, leaving?: { current: boolean }): void {
  const check = useRef(unsaved);
  useEffect(() => {
    check.current = unsaved;
  });
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (leaving?.current || !check.current()) return;
      event.preventDefault();
      // Older browsers need a value; they show their own words, not this.
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [leaving]);
}

export interface RefreshKeep {
  /** Something in the form changed: keep its unsaved words a moment from now (or forget them). */
  changed: () => void;
  /** Keep them now (after a save that failed, or words put back). */
  keepNow: () => void;
  /** Forget them (pressed to save, saved, or typed away). */
  forget: () => void;
}

/**
 * Keeps a form's unsaved words with the web server for a Refresh (reason `refresh`,
 * lib/form-resume.ts): a moment after the last change, and on the way out when Refresh is
 * pressed sooner. Shared by ActionForm, the Studio box and the photo shoot.
 *
 * - `unsaved`: whether the form holds words not saved yet;
 * - `entry`: what to keep (callers leave out passwords and codes);
 * - `where`: the page and the form's identity, to forget the right one;
 * - `ready`: false while a kept form may still be on its way back (it would be overwritten);
 * - `leaving`: the page is being left on purpose with another reason kept (sign in, update).
 */
export function useRefreshKeep(options: {
  unsaved: () => boolean;
  entry: () => ResumeEntry | null;
  where: () => { path: string; identity: string } | null;
  ready?: () => boolean;
  leaving?: { current: boolean };
}): RefreshKeep {
  const latest = useRef(options);
  useEffect(() => {
    latest.current = options;
  });
  const timer = useRef<number | null>(null);
  const kept = useRef(false);
  const keep = useMemo((): RefreshKeep & { stop: () => void; keepOut: (keepalive: boolean) => void } => {
    const stop = () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = null;
    };
    const keepOut = (keepalive: boolean) => {
      stop();
      const o = latest.current;
      if (o.leaving?.current || !o.unsaved()) return;
      kept.current = true;
      void keepForRefresh(o.entry(), keepalive);
    };
    const forget = () => {
      stop();
      const at = latest.current.where();
      if (!kept.current || !at) return;
      kept.current = false;
      void forgetForRefresh(at.path, at.identity);
    };
    return {
      stop,
      keepOut,
      forget,
      keepNow: () => keepOut(false),
      changed: () => {
        const o = latest.current;
        if (o.ready && !o.ready()) return;
        if (!o.unsaved()) return forget();
        stop();
        timer.current = window.setTimeout(() => keepOut(false), REFRESH_KEEP_MS);
      },
    };
  }, []);
  // Refresh pressed right after typing, before the moment passed: keep the words on the way out.
  useEffect(() => {
    const out = () => {
      if (timer.current !== null) keep.keepOut(true);
    };
    window.addEventListener("pagehide", out);
    return () => {
      window.removeEventListener("pagehide", out);
      keep.stop();
    };
  }, [keep]);
  return keep;
}
