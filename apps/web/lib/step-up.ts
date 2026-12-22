/**
 * MFA step-up (backlog 1.2.8). Sensitive changes answer 401 `insufficient_user_authentication`
 * (RFC 9470) until the person has signed in again with a second factor. The web app sends
 * them through sign-in once more with `prompt=login` and the API's `max_age`, then back to
 * the page they were on, where they press the same button again.
 */

export const STEP_UP_CODE = "insufficient_user_authentication";
const DEFAULT_MAX_AGE = 300;

/** The API's `max_age` from the problem detail, or the default when it is missing. */
export function stepUpMaxAge(detail: unknown): number {
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const value = (detail as Record<string, unknown>).max_age;
    if (typeof value === "number" && Number.isInteger(value) && value >= 0) return value;
  }
  return DEFAULT_MAX_AGE;
}

// Query keys pages use to say an earlier action worked ("?done=role"). Coming back from
// the second factor with one still on would show "Role changed." for a change not yet made.
const RESULT_KEYS = ["done", "decided", "saved", "stopped"];

/** `returnTo` without the result flags of an earlier action. */
export function withoutResult(returnTo: string): string {
  const [path, search = ""] = returnTo.split("?", 2);
  const query = new URLSearchParams(search);
  for (const key of RESULT_KEYS) query.delete(key);
  const rest = query.toString();
  return rest ? `${path}?${rest}` : path!;
}

/** What a form says when the API asks for the sign-in code: named after the button pressed. */
export function stepUpMessage(buttonLabel?: string): string {
  const again = buttonLabel ? `press “${buttonLabel}” again` : "try again";
  return `Confirm it's you with your sign-in code, then ${again}. Nothing was changed.`;
}

/**
 * `returnTo` with what the person typed in `names`, so the page can fill it in again after the
 * sign-in code (an emergency stop's reason should not have to be typed twice). Empty values and
 * anything past 500 characters are left out.
 */
export function withKept(returnTo: string, data: FormData | null | undefined, names: readonly string[]): string {
  if (!data || names.length === 0) return returnTo;
  const [path, search = ""] = returnTo.split("?", 2);
  const query = new URLSearchParams(search);
  for (const name of names) {
    const value = data.get(name);
    if (typeof value === "string" && value.trim() && value.length <= 500) query.set(name, value);
    else query.delete(name);
  }
  const rest = query.toString();
  return rest ? `${path}?${rest}` : path!;
}

/** Where "Confirm it's you" leads: sign-in again, then back to `returnTo`. */
export function stepUpHref(returnTo: string, maxAge: number): string {
  const query = new URLSearchParams({ step_up: "1", max_age: String(maxAge), returnTo: withoutResult(returnTo) });
  return `/auth/login?${query.toString()}`;
}

/** Reads `max_age` from the sign-in URL: a whole number of seconds, at most an hour. */
export function parseMaxAge(value: string | null): number {
  if (value === null || !/^\d{1,4}$/.test(value)) return 0;
  return Math.min(Number(value), 3600);
}

/** Local and CI sign-in stands in for an authenticator app with any six digits. */
export const DEV_CODE = /^\d{6}$/;
