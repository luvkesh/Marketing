import { describe, expect, it } from "vitest";

import type { ApiClient } from "@mos/api-client";

import { ROLE_PERMISSIONS } from "@/lib/roles";
import { readWaiting, readWaitingBadge, WAITING_LIMIT, waitingBadge, waitingBadgeOf } from "@/lib/waiting";

const ME = "u-me";

/** A client that answers each path with the rows given (unknown paths: empty lists). */
function fakeClient(rows: Record<string, unknown>) {
  const asked: string[] = [];
  const client = {
    GET: (path: string) => {
      asked.push(path);
      const key = Object.keys(rows).find((k) => path.endsWith(k));
      return Promise.resolve({ data: key ? rows[key] : [] });
    },
  } as unknown as ApiClient;
  return { client, asked };
}

const request = (id: string, requester: string, extra: Record<string, unknown> = {}) => ({
  id,
  required_permission: "approvals.decide",
  you_may_self_approve: false,
  action_request: { requester_type: "user", requester_ref: requester, payload: {}, target_ref: {}, action_type: "publish.post" },
  ...extra,
});

describe("one waiting count for the top bar and Home (lib/waiting.ts)", () => {
  it("counts what this person may decide, from every list, each once", async () => {
    const { client } = fakeClient({
      "/approvals": [request("a1", "u-other"), request("a2", ME)],
      "/claims": [
        { id: "c1", status: "pending_approval", you_may_decide: true },
        { id: "c2", status: "pending_approval", you_may_decide: false },
      ],
      "/briefs": [{ id: "b1", status: "in_review", checks_passed: true, you_may_self_approve: false, submitted_by_id: "u-other", created_by_id: "u-other", topic: "Hills" }],
      // The Studio kinds are taken from the Studio lists; only planning comes from here.
      "/waiting-decisions": [
        { kind: "brief", id: "b1", title: "Hills", you_may_decide: true },
        { kind: "strategy", id: "s1", title: "Plan", you_may_decide: true },
        { kind: "month_kit", id: "k1", month: "2027-01-01", you_may_decide: false },
      ],
      "/sites": [{ id: "site1", name: "Site" }],
      "/changes": [
        { id: "ch1", created_by: "u-other", qa: { outcome: "passed" }, submitted_at: "2026-12-20T00:00:00Z" },
        { id: "ch2", created_by: ME, qa: { outcome: "passed" }, submitted_at: "2026-12-21T00:00:00Z" },
      ],
    });
    const w = await readWaiting(client, "o", "b", { id: ME }, ROLE_PERMISSIONS.owner!);
    expect(w.decides).toBe(true);
    expect(w.counts).toEqual({ approvals: 1, statements: 1, drafts: 2, changes: 1, total: 5 });
    expect(w.drafts?.map((d) => d.kind)).toEqual(["brief", "strategy"]);
    // One's own request and website change wait for someone else.
    expect(w.others).toBe(2);
    expect(waitingBadge(w)).toBe(5);
  });

  it("gives no badge to someone who may decide nothing", async () => {
    const { client, asked } = fakeClient({ "/approvals": [request("a1", "u-other")] });
    const w = await readWaiting(client, "o", "b", { id: ME }, ROLE_PERMISSIONS.viewer!);
    expect(waitingBadge(w)).toBeNull();
    expect(asked.some((p) => p.endsWith("/approvals"))).toBe(false);
    // Home still shows what waits for an approver.
    const home = await readWaiting(client, "o", "b", { id: ME }, ROLE_PERMISSIONS.viewer!, { informOthers: true });
    expect(home.decides).toBe(false);
    expect(home.approvals).toHaveLength(1);
  });

  it("counts a month plan a marketer may approve and a post waiting to go up by hand", async () => {
    const { client } = fakeClient({
      "/waiting-decisions": [{ kind: "month_kit", id: "k1", month: "2027-01-01", you_may_decide: true }],
      "/publications": [{ id: "p1", status: "awaiting_person", channel: "instagram", format: "post" }],
      "/approvals": [request("a1", "u-other")],
    });
    const w = await readWaiting(client, "o", "b", { id: ME }, ROLE_PERMISSIONS.marketer!);
    expect(w.decides).toBe(true);
    // The request needs approval rights a marketer does not hold: not theirs to decide.
    expect(w.counts.approvals).toBe(0);
    expect(w.drafts?.map((d) => d.kind)).toEqual(["month_kit", "hand_post"]);
    expect(waitingBadge(w)).toBe(2);
  });
});

describe("the top bar's number in one request (readWaitingBadge)", () => {
  it("reads only the API's count, once", async () => {
    const { client, asked } = fakeClient({
      "/waiting-count": { decides: true, approvals: 1, statements: 1, drafts: 2, changes: 1, total: 5, full: false },
    });
    expect(await readWaitingBadge(client, "o", "b")).toBe(5);
    expect(asked).toEqual(["/api/v1/orgs/{org_id}/brands/{brand_id}/waiting-count"]);
  });

  it("shows no number when the count cannot be read, or nothing is for this person", async () => {
    const failing = { GET: () => Promise.reject(new Error("429")) } as unknown as ApiClient;
    expect(await readWaitingBadge(failing, "o", "b")).toBeNull();
    const empty = { GET: () => Promise.resolve({ data: undefined }) } as unknown as ApiClient;
    expect(await readWaitingBadge(empty, "o", "b")).toBeNull();
    expect(waitingBadgeOf({ decides: false, total: 0, full: false })).toBeNull();
    expect(waitingBadgeOf({ decides: true, total: 0, full: false })).toBe(0);
  });

  it("says there may be more when the API read its most, as waitingBadge does", () => {
    expect(waitingBadgeOf({ decides: true, total: 100, full: true })).toBe(WAITING_LIMIT + 100);
  });
});
