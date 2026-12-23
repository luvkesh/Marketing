import { randomUUID } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { beforeEach, describe, expect, it, vi } from "vitest";

import { ALREADY_SENT, STALE_PAGE, keyFor, sentProblem } from "@/lib/idempotency";

/**
 * Bugs t1-3 / t2-3 / t2-4 (2026-12-22): replies, publishing, listing changes, CRM pushes,
 * website changes and draft approvals made their idempotency key inside the server action,
 * so a second press, a retry after a lost answer or a resubmitted form was a second reply to
 * the customer. The key is now made when the page is shown and bound to the action.
 */

const posted: { path: string; body: unknown }[] = [];
let status = 201;
let problem: unknown = null;

vi.mock("next/cache", () => ({ revalidatePath: () => undefined }));
vi.mock("next/navigation", () => ({ redirect: () => undefined }));
vi.mock("@/lib/api", () => ({
  api: async () => ({
    POST: async (path: string, init: { body: unknown }) => {
      posted.push({ path, body: init.body });
      return problem
        ? { error: problem, response: new Response(null, { status: 409 }) }
        : { data: { id: "r1", records: 2, mode: "api", status: "queued" }, response: new Response(null, { status }) };
    },
  }),
}));

const PRESS_ID = randomUUID();
const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
};
const keys = () => posted.map((p) => (p.body as { idempotency_key: string }).idempotency_key);

beforeEach(() => {
  posted.length = 0;
  status = 201;
  problem = null;
});

describe("keyFor", () => {
  it("takes the page's UUID and says what it is for", () => {
    expect(keyFor("reply", PRESS_ID)).toBe(`reply-${PRESS_ID}`);
    expect(keyFor("reply", PRESS_ID.toUpperCase())).toBe(`reply-${PRESS_ID}`);
  });
  it("refuses anything that is not a UUID", () => {
    for (const bad of ["", "abc", `${PRESS_ID}x`, `x${PRESS_ID}`, PRESS_ID.replaceAll("-", ""), undefined, null, 7]) {
      expect(keyFor("reply", bad)).toBeNull();
    }
  });
});

describe("sentProblem", () => {
  it("says a key already used calmly, as the first press's request", () => {
    expect(sentProblem({ status: 409, code: "idempotency_conflict", title: "this key is in use" })).toEqual({ ok: ALREADY_SENT });
  });
  it("keeps other refusals as errors", () => {
    expect(sentProblem({ status: 409, code: "integration_not_connected", title: "reconnect it first" }).error).toBeTruthy();
  });
});

describe("a reply sent twice from the same page", () => {
  it("sends the page's key both times, and the second answer reads Already sent", async () => {
    const { replyToComment } = await import("@/app/o/[org]/b/[brand]/community/actions");
    const first = await replyToComment("o", "b", "c", PRESS_ID, {}, form({ text: "Thanks!" }));
    status = 200; // the API found the first reply
    const second = await replyToComment("o", "b", "c", PRESS_ID, {}, form({ text: "Thanks!" }));
    expect(keys()).toEqual([`reply-${PRESS_ID}`, `reply-${PRESS_ID}`]);
    expect(first.ok).toMatch(/^Queued/);
    expect(second).toEqual({ ok: ALREADY_SENT });
  });

  it("a key used for other words is the first reply, not an error", async () => {
    const { replyToReview } = await import("@/app/o/[org]/b/[brand]/reviews/actions");
    problem = { status: 409, code: "idempotency_conflict", title: "this key was used for another reply" };
    expect(await replyToReview("o", "b", "r", PRESS_ID, {}, form({ text: "Changed words" }))).toEqual({ ok: ALREADY_SENT });
  });

  it("sends nothing when the page gave no proper key", async () => {
    const { replyFromInbox } = await import("@/app/o/[org]/b/[brand]/inbox/actions");
    expect(await replyFromInbox("o", "b", "comment", "c", "not-a-key", {}, form({ text: "Hi" }))).toEqual(STALE_PAGE);
    expect(posted).toEqual([]);
  });

  it("each external action sends the key it was given", async () => {
    const studio = await import("@/app/o/[org]/b/[brand]/studio/actions");
    const listing = await import("@/app/o/[org]/b/[brand]/listing/actions");
    const leads = await import("@/app/o/[org]/b/[brand]/leads/actions");
    const website = await import("@/app/o/[org]/b/[brand]/website/actions");
    const conversations = await import("@/app/o/[org]/b/[brand]/conversations/actions");
    const inbox = await import("@/app/o/[org]/b/[brand]/inbox/actions");
    await inbox.replyFromInbox("o", "b", "review", "r", PRESS_ID, {}, form({ text: "Hi" }));
    await studio.schedulePublication("o", "b", "a", "UTC", PRESS_ID, {}, form({}));
    await studio.changePost("o", "b", "a", "p", "delete", PRESS_ID);
    await listing.postUpdate("o", "b", "acc", PRESS_ID, {}, form({ summary: "Open late today" }));
    await leads.sendToCrm("o", "b", PRESS_ID, {}, form({ account: "acc", min_score: "30" }));
    await website.changeStep("o", "b", "s", "ch", "publish", PRESS_ID, {}, form({}));
    await website.changeStep("o", "b", "s", "ch", "rollback", PRESS_ID, {}, form({}));
    await website.connectVitals("o", "b", "s", PRESS_ID, {}, form({ platform: "simulated_web_vitals" }));
    await conversations.approveDraft("o", "b", "d", PRESS_ID, {}, form({}));
    expect(keys()).toEqual(
      ["review-reply", "pub", "change", "listing", "crm", "site-publish", "site-rollback", "vitals", "approve"].map((w) => `${w}-${PRESS_ID}`),
    );
  });
});

/** No server action makes its own key: a key made there is new on every press. */
describe("server actions", () => {
  const app = fileURLToPath(new URL("../app", import.meta.url));
  const walk = (dir: string): string[] =>
    readdirSync(dir).flatMap((name) => {
      const path = join(dir, name);
      return statSync(path).isDirectory() ? walk(path) : name === "actions.ts" ? [path] : [];
    });
  it("never mint an idempotency key inside the action", () => {
    const minting = walk(app).filter((path) => /randomUUID|uuid\(\)/.test(readFileSync(path, "utf8")));
    expect(minting.map((p) => relative(app, p))).toEqual([]);
  });
});
