import { createApiClient } from "@mos/api-client";
import { afterEach, describe, expect, it, vi } from "vitest";

import { API_BAD_ANSWER, API_TIMEOUT, API_UNREACHABLE, apiGuard, checkedAnswer, failedCall } from "@/lib/api-guard";
import { MAYBE_SAVED, problemState } from "@/lib/form";

/**
 * A call to the API that fails on the way (rough-conditions hunt t1-1, t1-2, t1-4, t1-9): the
 * page gets a Problem it can explain, and the form says the save may have gone through.
 */
const json = (body: string, status = 200) => new Response(body, { status, headers: { "content-type": "application/json" } });

async function codeOf(response: Response): Promise<string | undefined> {
  return ((await response.json()) as { code?: string }).code;
}

describe("answers that are not the API's own", () => {
  it("passes the API's own answers through untouched", async () => {
    const ok = json('{"id":"abc"}');
    expect(await checkedAnswer(ok)).toBe(ok);
    const problem = json('{"status":409,"code":"conflict","title":"x"}', 409);
    expect(await checkedAnswer(problem)).toBe(problem);
    const file = new Response("a,b\n1,2", { headers: { "content-type": "text/csv" } });
    expect(await checkedAnswer(file)).toBe(file);
    const none = new Response(null, { status: 204 });
    expect(await checkedAnswer(none)).toBe(none);
  });

  it("turns a gateway's HTML error page into a Problem, keeping its status", async () => {
    const gateway = new Response("<html><body>502 Bad Gateway</body></html>", { status: 502, headers: { "content-type": "text/html" } });
    const answer = await checkedAnswer(gateway);
    expect(answer.status).toBe(502);
    expect(await codeOf(answer)).toBe(API_BAD_ANSWER);
    const html404 = new Response("<html>nope</html>", { status: 404, headers: { "content-type": "text/html" } });
    expect((await checkedAnswer(html404)).status).toBe(502);
  });

  it("turns cut-off JSON into a Problem", async () => {
    const answer = await checkedAnswer(json('{"id": "abc", "name": '));
    expect(answer.status).toBe(502);
    expect(await codeOf(answer)).toBe(API_BAD_ANSWER);
  });

  it("tells a timeout from a broken connection", async () => {
    const timeout = new DOMException("The operation was aborted due to timeout", "TimeoutError");
    expect(await codeOf(failedCall(timeout))).toBe(API_TIMEOUT);
    const wrapped = new TypeError("fetch failed", { cause: timeout });
    expect(await codeOf(failedCall(wrapped))).toBe(API_TIMEOUT);
    expect(await codeOf(failedCall(new TypeError("fetch failed", { cause: new Error("read ECONNRESET") })))).toBe(API_UNREACHABLE);
  });
});

describe("the client the pages use", () => {
  afterEach(() => vi.unstubAllGlobals());

  const client = (fetcher: (request: Request) => Promise<Response>, timeoutMs?: number) => {
    vi.stubGlobal("fetch", fetcher);
    const c = createApiClient("https://api.test", "t");
    c.use(apiGuard(timeoutMs));
    return c;
  };

  it("answers a dropped connection with a Problem instead of throwing", async () => {
    const c = client(() => Promise.reject(new TypeError("fetch failed")));
    const result = await c.GET("/api/v1/me");
    expect(result.data).toBeUndefined();
    expect(result.error).toMatchObject({ status: 502, code: API_UNREACHABLE });
    expect(problemState(result.error).error).toBe(MAYBE_SAVED.unreachable);
  });

  it("answers broken JSON after a save with 'it may have been saved'", async () => {
    const c = client(() => Promise.resolve(json('{"id": "abc", "name": ')));
    const result = await c.GET("/api/v1/me");
    expect(problemState(result.error).error).toBe(MAYBE_SAVED.badAnswer);
  });

  it("stops waiting after the time limit", async () => {
    const c = client(
      (request) =>
        new Promise((_, reject) => {
          request.signal.addEventListener("abort", () => reject(request.signal.reason));
        }),
      30,
    );
    const result = await c.GET("/api/v1/me");
    expect(result.error).toMatchObject({ status: 504, code: API_TIMEOUT });
    expect(problemState(result.error).error).toBe(MAYBE_SAVED.timeout);
  });
});

describe("a form's message for an answer that is not a Problem", () => {
  it("says it may have been saved when a page came back instead of the API's answer", () => {
    expect(problemState("<html>502 Bad Gateway</html>").error).toBe(MAYBE_SAVED.badAnswer);
    expect(problemState(undefined).error).toBe("That did not work. Try again.");
  });
});
