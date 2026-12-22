import type { ApiClient } from "@mos/api-client";

type Middleware = Parameters<ApiClient["use"]>[0];

/**
 * Keeps a failed call to the API a plain answer the page can explain, never a crash.
 *
 * Without it a dropped connection, a reset, a cut-off or broken JSON body, or an HTML page
 * from a gateway in front of the API (502, 503, 504) made openapi-fetch throw, or gave a
 * string the forms could not read: the whole page became "Something went wrong" and what was
 * typed was gone, or the form said "Try again" after the API had already saved (rough-
 * conditions hunt, t1-1, t1-2, t1-4). A call that never answers waited five minutes (t1-9).
 *
 * Each of those becomes a Problem with its own code, so `problemState` (lib/form.ts) says in
 * plain words that the save may or may not have gone through, and to check before pressing again.
 */

/** How long one call to the API may take before the page stops waiting. */
export const API_TIMEOUT_MS = 60_000;

/** The API could not be reached, or the connection broke before it answered. */
export const API_UNREACHABLE = "api_unreachable";
/** The API (or something in front of it) answered with something that is not its own answer. */
export const API_BAD_ANSWER = "api_bad_answer";
/** The API took longer than `API_TIMEOUT_MS`. */
export const API_TIMEOUT = "api_timeout";

/** The answer openapi-fetch reads in place of the one that failed. */
export function problemResponse(status: number, code: string, title: string): Response {
  return new Response(JSON.stringify({ status, code, title }), {
    status,
    headers: { "content-type": "application/problem+json" },
  });
}

const isJson = (response: Response) => /[/+]json\b/i.test(response.headers.get("content-type") ?? "");

function timedOut(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  if (error.name === "TimeoutError") return true;
  const cause = (error as { cause?: unknown }).cause;
  return cause instanceof Error && cause.name === "TimeoutError";
}

/** What a thrown fetch error stands for. */
export function failedCall(error: unknown): Response {
  if (timedOut(error)) return problemResponse(504, API_TIMEOUT, "The API took too long to answer");
  return problemResponse(502, API_UNREACHABLE, "The API could not be reached");
}

/**
 * The API's answer as it is when it is its own (JSON, or a file it sends on purpose), else a
 * Problem: an error page that is not JSON, or JSON that does not parse.
 */
export async function checkedAnswer(response: Response): Promise<Response> {
  if (response.status === 204 || response.status === 304) return response;
  if (!response.ok) {
    if (isJson(response)) {
      const text = await response.clone().text().catch(() => null);
      if (text !== null && parses(text)) return response;
    }
    return problemResponse(response.status >= 500 ? response.status : 502, API_BAD_ANSWER, "The API's answer could not be read");
  }
  if (!isJson(response)) return response;
  let text: string;
  try {
    text = await response.clone().text();
  } catch {
    // The body broke off part way (a reset after the headers).
    return problemResponse(502, API_BAD_ANSWER, "The API's answer broke off");
  }
  return text === "" || parses(text) ? response : problemResponse(502, API_BAD_ANSWER, "The API's answer could not be read");
}

function parses(text: string): boolean {
  try {
    JSON.parse(text);
    return true;
  } catch {
    return false;
  }
}

/** The middleware for every client the pages and their actions use (lib/api.ts). */
export function apiGuard(timeoutMs = API_TIMEOUT_MS): Middleware {
  return {
    onRequest({ request }) {
      // A controller the timer holds, not AbortSignal.timeout: a timeout signal that only the
      // request follows can be garbage-collected before it fires, and the call waits forever.
      // The limit covers reading the answer too, so it is not cleared when the headers arrive.
      // The timer holds the new request too: the request follows the controller's signal only
      // weakly, so without it nothing would be left to abort.
      const limit = new AbortController();
      request.signal.addEventListener("abort", () => limit.abort(request.signal.reason), { once: true });
      const limited = new Request(request, { signal: limit.signal });
      const timer = setTimeout(() => {
        if (!limited.signal.aborted) limit.abort(new DOMException("The API took too long to answer", "TimeoutError"));
      }, timeoutMs);
      (timer as { unref?: () => void }).unref?.();
      return limited;
    },
    onResponse({ response }) {
      return checkedAnswer(response);
    },
    onError({ error }) {
      return failedCall(error);
    },
  };
}
