/**
 * Keeps what a person typed in a form across a page reload, for two cases where the save has
 * to leave the page first:
 *
 * - `step_up`: the change needs a fresh sign-in with the second factor. Save takes the person
 *   to "Confirm it's you" and, back on the page, saves again by itself (owner, 2026-12-22:
 *   "the re-auth process should be on the Save button").
 * - `update`: a new version of the app went live while the page was open, so the page's save
 *   no longer exists on the server (Next.js "Failed to find Server Action"). The page reloads
 *   and puts back what was typed; the person presses Save again.
 * - `sign_in`: the sign-in ended while the page was open. Save goes to sign in again and,
 *   back on the page, puts back what was typed; the person presses Save again (a sign-in may
 *   be someone else's, so it never saves by itself).
 * - `early`: a press before the page was ready, which the browser sent by itself. The page
 *   the server answers with shows the form empty; when the save did not go through (refused,
 *   or "Confirm it's you"), what was typed comes back.
 * - `refresh`: words typed and not saved yet, kept a moment after the person stops typing
 *   (owner, 2026-12-29: a Refresh should continue where the person left off). They come back
 *   only when the page is reloaded (not on a later visit), and are forgotten once saved.
 *   Password fields are never kept for this.
 *
 * What was typed never goes into the browser's own storage (Semgrep mos-web-no-browser-storage):
 * the web server keeps it for ten minutes in a sealed, httpOnly cookie (app/form-resume/route.ts),
 * next to a flag cookie that says only that something is waiting. A form takes it back only on
 * the same page and when its own identity (its button and the values the server put in its
 * hidden fields) is the same, so it never lands in another form.
 */

/** The sealed cookie that keeps the form, and the flag the page can read. */
export const RESUME_COOKIE = "mos_form_resume";
export const RESUME_FLAG = "mos_form_resume_waiting";
export const RESUME_MAX_AGE_MS = 10 * 60 * 1000;

/** The route that keeps forms; the sealed cookies are sent only there. */
export const RESUME_PATH = "/form-resume";
/** A long form is split over at most this many cookies, each under a browser's 4 KB limit. */
export const RESUME_CHUNKS = 3;
export const RESUME_CHUNK_SIZE = 3600;
/**
 * The most the request to the route may carry in cookies, with the others it carries (sign-ins):
 * Node's web server refuses a request whose headers pass 16 KB.
 */
export const RESUME_HEADER_BUDGET = 13_000;

export const resumeChunkName = (i: number): string => `${RESUME_COOKIE}_${i}`;

/** How much sealed text the cookies may hold, given the other cookies the browser sends. */
export function resumeBudget(otherCookies: number): number {
  return Math.max(0, Math.min(RESUME_CHUNKS * RESUME_CHUNK_SIZE, RESUME_HEADER_BUDGET - otherCookies));
}

/** The sealed text in cookie-sized parts, or null when it does not fit the budget. */
export function splitSealed(sealed: string, budget: number): string[] | null {
  if (sealed.length > budget) return null;
  const parts: string[] = [];
  for (let at = 0; at < sealed.length; at += RESUME_CHUNK_SIZE) parts.push(sealed.slice(at, at + RESUME_CHUNK_SIZE));
  return parts.length <= RESUME_CHUNKS ? parts : null;
}

export type ResumeReason = "step_up" | "update" | "sign_in" | "early" | "refresh";
const REASONS: readonly ResumeReason[] = ["step_up", "update", "sign_in", "early", "refresh"];

/** How long after the last key a form's unsaved words are kept for a Refresh. */
export const REFRESH_KEEP_MS = 1200;

/**
 * Whether a kept form may come back to a page that arrived this way: one kept for a Refresh
 * only when the page was reloaded, the others (sign-in, confirmation, update) on any arrival.
 */
export function comesBackOn(reason: ResumeReason, reloaded: boolean): boolean {
  return reason !== "refresh" || reloaded;
}

/** Whether this document was opened by a Refresh (the browser's reload). */
export function wasReloaded(clock: Pick<Performance, "getEntriesByType"> | undefined = globalThis.performance): boolean {
  const page = clock?.getEntriesByType?.("navigation")[0] as PerformanceNavigationTiming | undefined;
  return page?.type === "reload";
}

export interface ResumeEntry {
  reason: ResumeReason;
  path: string;
  identity: string;
  fields: [string, string][];
  /** The button pressed, when it carried its own name and value (ActionForm `also`). */
  submitter?: [string, string];
  /**
   * Hidden fields a picker on the page filled in (places, a currency), which the server did
   * not render: they come back to the picker, which listens for `RESTORE_EVENT`.
   */
  picked?: [string, string][];
  /** A file had been chosen: files cannot be kept, so the person chooses it again. */
  files?: boolean;
  at: number;
}

/** Sent to a hidden field when a kept value comes back, for the picker that owns it. */
export const RESTORE_EVENT = "mos:restore";

/** What tells one form from another on a page: its button and its hidden fields. */
export function formIdentity(label: string, hidden: readonly (readonly [string, string])[]): string {
  const sorted = [...hidden].map(([n, v]) => `${n}=${v}`).sort();
  return JSON.stringify([label, sorted]);
}

/** The typed fields worth keeping: text, choices and ticks; never files or hidden fields. */
export function typedFields(
  entries: Iterable<[string, FormDataEntryValue]>,
  hiddenNames: ReadonlySet<string>,
): [string, string][] {
  const out: [string, string][] = [];
  for (const [name, value] of entries) {
    if (typeof value !== "string" || hiddenNames.has(name)) continue;
    out.push([name, value]);
  }
  return out;
}

/** A kept form as the browser sent it, or null when it is not one. */
export function parseEntry(value: unknown): ResumeEntry | null {
  if (!value || typeof value !== "object") return null;
  const v = value as Partial<ResumeEntry>;
  const pair = (x: unknown): x is [string, string] =>
    Array.isArray(x) && x.length === 2 && x.every((y) => typeof y === "string");
  if (
    !REASONS.includes(v.reason as ResumeReason) ||
    typeof v.path !== "string" ||
    !v.path.startsWith("/") ||
    typeof v.identity !== "string" ||
    typeof v.at !== "number" ||
    !Array.isArray(v.fields) ||
    v.fields.length > 200 ||
    !v.fields.every(pair) ||
    (v.picked !== undefined && (!Array.isArray(v.picked) || v.picked.length > 50 || !v.picked.every(pair)))
  ) {
    return null;
  }
  return {
    reason: v.reason as ResumeReason,
    path: v.path,
    identity: v.identity,
    fields: v.fields,
    at: v.at,
    ...(pair(v.submitter) ? { submitter: v.submitter } : {}),
    ...(v.picked?.length ? { picked: v.picked } : {}),
    ...(v.files === true ? { files: true } : {}),
  };
}

/** Whether a kept form is still fresh and belongs to this form on this page. */
export function belongsHere(entry: ResumeEntry, path: string, identity: string, now = Date.now()): boolean {
  return now - entry.at <= RESUME_MAX_AGE_MS && now >= entry.at - 60_000 && entry.path === path && entry.identity === identity;
}

/** Next.js's message when the page's save is from another build of the app. */
export function isOldPageError(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  return error.name === "UnrecognizedActionError" || /Server Action .* was not found on the server/.test(error.message);
}

/**
 * Hidden fields whose value changed since the form first showed: a picker on the page set
 * them (PlacePicker, CurrencyPicker). The rest were rendered by the server and tell the form apart.
 */
export function pickedFields(
  atMount: readonly (readonly [string, string])[],
  now: readonly (readonly [string, string])[],
): [string, string][] {
  const before = new Map<string, string[]>();
  for (const [n, v] of atMount) before.set(n, [...(before.get(n) ?? []), v]);
  const after = new Map<string, string[]>();
  for (const [n, v] of now) after.set(n, [...(after.get(n) ?? []), v]);
  const out: [string, string][] = [];
  for (const [n, values] of after) {
    if (JSON.stringify(values) !== JSON.stringify(before.get(n) ?? [])) for (const v of values) out.push([n, v]);
  }
  return out;
}

/** Where a Next.js redirect thrown out of a server action goes, or null when it is not one. */
export function redirectTarget(error: unknown): string | null {
  const digest = (error as { digest?: unknown } | null)?.digest;
  if (typeof digest !== "string" || !digest.startsWith("NEXT_REDIRECT;")) return null;
  // NEXT_REDIRECT;<push|replace>;<url>;<status>;
  const parts = digest.split(";");
  return parts.slice(2, -2).join(";") || null;
}

/** Whether a redirect is the one that sends a person whose sign-in ended to sign in again. */
export function isSignInAgain(target: string | null): target is string {
  return target !== null && /^\/auth\/login(\?|$)/.test(target);
}

/** Next.js's own errors (redirects, not found) that its router handles: never caught by a form. */
export function isNavigationError(error: unknown): boolean {
  const digest = (error as { digest?: unknown } | null)?.digest;
  return typeof digest === "string" && (digest.startsWith("NEXT_REDIRECT;") || digest.startsWith("NEXT_HTTP_ERROR_FALLBACK;") || digest === "NEXT_NOT_FOUND");
}

/** What a save that broke on the way says, when nothing better is known. */
export function brokenSaveMessage(error: unknown, online: boolean): "offline" | "unreachable" | "unknown" {
  if (!online) return "offline";
  // The browser could not reach the web server at all ("Failed to fetch", "Load failed",
  // "NetworkError when attempting to fetch resource").
  if (error instanceof TypeError) return "unreachable";
  return "unknown";
}

/**
 * A press before the page was ready, as the page's first script saw it (lib/early-press.ts):
 * the form's mark, its fields and its hidden fields. Made into an entry like the others.
 */
export function earlyEntry(value: unknown): ResumeEntry | null {
  if (!value || typeof value !== "object") return null;
  const v = value as { path?: unknown; mark?: unknown; values?: unknown; hidden?: unknown; files?: unknown };
  const pairs = (x: unknown): x is [string, string][] =>
    Array.isArray(x) && x.length <= 200 && x.every((p) => Array.isArray(p) && p.length === 2 && p.every((y) => typeof y === "string"));
  if (typeof v.path !== "string" || typeof v.mark !== "string" || !pairs(v.values) || !pairs(v.hidden)) return null;
  const hidden = v.hidden.filter(([n]) => !n.startsWith("$ACTION"));
  return parseEntry({
    reason: "early",
    path: v.path,
    identity: formIdentity(v.mark, hidden),
    fields: typedFields(
      v.values.filter(([n]) => !n.startsWith("$ACTION")),
      new Set(hidden.map(([n]) => n)),
    ),
    ...(v.files === true ? { files: true } : {}),
    at: Date.now(),
  });
}

/** What a form says once what was typed is back, or null when nothing needs saying. */
export function restoredNote(
  reason: ResumeReason,
  { files = false, unpicked = false, lone = false }: { files?: boolean; unpicked?: boolean; lone?: boolean } = {},
): string | null {
  const again: string[] = [];
  if (files) again.push("Choose the file again: files can't be kept while the page reloads.");
  if (unpicked) again.push("Some of your picks could not be put back: pick them again.");
  const more = again.length ? ` ${again.join(" ")}` : "";
  switch (reason) {
    case "update":
      return lone
        ? `The app was just updated. Press it again.${more}`
        : `The app was just updated, so the page reloaded. What you typed is back: press the button again.${more}`;
    case "sign_in":
      return lone
        ? `You're signed in again. Press it again.${more}`
        : `You're signed in again. What you typed is back: press the button again to save it.${more}`;
    case "step_up":
      // Said only when it could not save by itself (a file, a pick, a field still to fill in).
      return `You confirmed it's you, but it is not saved yet: check the form and press the button again.${more}`;
    case "early":
      return again.length ? again.join(" ") : null;
    case "refresh":
      return `What you typed before the page reloaded is back. It is not saved yet: press the button to save it.${more}`;
  }
}

/** The form could not be kept: it stays on the page, and says how not to lose it. */
export const NOT_KEPT = {
  update:
    "The app was just updated, and what you typed is too long to keep while the page reloads. Copy it somewhere safe, then refresh the page, paste it back and press the button again.",
  sign_in:
    "Your sign-in ended, and what you typed is too long to keep while you sign in again. Copy it somewhere safe first, then sign in again.",
  step_up:
    "What you typed is too long to keep while you confirm it's you. Copy it somewhere safe first, then confirm it's you and paste it back.",
} as const;

/** The sign-in address, coming back to `here` (the page with the form) whatever the action named. */
export function signInHere(target: string, here: string): string {
  const url = new URL(target, "http://x");
  url.searchParams.set("returnTo", here);
  return `${url.pathname}?${url.searchParams.toString()}`;
}
