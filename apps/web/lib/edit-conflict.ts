import { isProblem } from "@mos/api-client";

/**
 * Two people editing the same thing (bug t3-1): a form sends the version (or updated_at) it
 * was loaded with, and the API refuses with 409 ``version_conflict`` when someone saved
 * since. These read that field back and say what happened in plain words.
 */

/** The version a form was loaded with, as the API's ``expected_version`` (0: none yet). */
export function expectedVersion(form: FormData): number | undefined {
  const raw = form.get("expected_version");
  if (typeof raw !== "string" || !/^\d{1,9}$/.test(raw)) return undefined;
  return Number(raw);
}

/** The sentence for a save refused because someone else changed ``what`` meanwhile, or null. */
export function changedMeanwhile(error: unknown, what: string): string | null {
  if (!isProblem(error) || error.code !== "version_conflict") return null;
  return `Someone changed this ${what} while you were editing. Reload to see their changes.`;
}
