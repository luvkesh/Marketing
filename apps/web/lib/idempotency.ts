import { isProblem } from "@mos/api-client";

import { type FormState, problemState } from "./form";

/**
 * Idempotency keys for the actions that reach outside the app (a reply, a post, a listing
 * change, a CRM push, a website change). CLAUDE.md rule 10.
 *
 * The key is made once when the page is shown (`randomUUID()` bound to the action on the
 * page, as the email and WhatsApp send pages do), never inside the action: a key made there
 * is new on every press, so a second press, a retry after a lost answer or a form the
 * browser sends again is a second reply to the customer. With the page's key the API finds
 * the first request and answers with it (200), and nothing is sent twice. After a success the
 * page is shown again and makes a new key, so the next reply is a new one.
 */

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The key to send, `<what>-<page's key>`, or null when what came is not a UUID. */
export function keyFor(what: string, key: unknown): string | null {
  return typeof key === "string" && UUID.test(key) ? `${what}-${key.toLowerCase()}` : null;
}

/** Said when the page sent no proper key (a page from before an update). Nothing was sent. */
export const STALE_PAGE: FormState = { error: "This page is out of date. Refresh it, then press again." };

/** Said when a press is the same request as an earlier one from this page. */
export const ALREADY_SENT = "Already sent from this page, so it was not sent again. Refresh the page to see it.";

/** The API answers 200, not 201 or 202, when the key is one it has seen: the first request. */
export function replayed(result: { response: Response }): boolean {
  return result.response.status === 200;
}

/**
 * A refusal, except the page's key already used (two presses that crossed, or a press after
 * the words were changed): the first press's request stands, which is not an error.
 */
export function sentProblem(error: unknown, problem: (error: unknown) => FormState = problemState): FormState {
  if (isProblem(error) && error.code === "idempotency_conflict") return { ok: ALREADY_SENT };
  return problem(error);
}
