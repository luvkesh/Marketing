import { describe, expect, it } from "vitest";

import { studioWaiting, studioWaitingLine, type StudioLists } from "@/lib/studio-review";
import { ROLE_PERMISSIONS } from "@/lib/roles";

const ME = "user-me";
const OTHER = "user-other";
const BASE = "/o/org/b/brand";

const waiting = { checks_passed: true, you_may_self_approve: false, submitted_by_id: OTHER };
const brief = (over: Partial<NonNullable<StudioLists["briefs"]>[number]> = {}) => ({
  id: "b1",
  status: "in_review",
  topic: "Monsoon hills",
  created_by_id: OTHER,
  ...waiting,
  ...over,
});
const master = (over: Partial<NonNullable<StudioLists["masters"]>[number]> = {}) => ({
  id: "m1",
  status: "in_qa",
  headline: "Cool hills this monsoon",
  concept: "Hills",
  author_user_id: OTHER,
  ...waiting,
  ...over,
});
const adaptation = (over: Partial<NonNullable<StudioLists["adaptations"]>[number]> = {}) => ({
  id: "a1",
  status: "in_qa",
  channel: "instagram",
  format: "feed_post",
  author_user_id: null,
  ...waiting,
  ...over,
});

const lists = (over: Partial<StudioLists> = {}): StudioLists => ({
  briefs: [brief()],
  masters: [master()],
  adaptations: [adaptation()],
  ...over,
});

describe("Studio drafts waiting for a person's review", () => {
  it("shows an approver each kind waiting for them, with a link to its Studio page", () => {
    const items = studioWaiting(lists(), ME, ROLE_PERMISSIONS.approver!, BASE)!;
    expect(items.map((i) => [i.kind, i.href])).toEqual([
      ["brief", `${BASE}/studio/briefs/b1`],
      ["master", `${BASE}/studio/content/m1`],
      ["adaptation", `${BASE}/studio/adaptations/a1`],
    ]);
    expect(items.map(studioWaitingLine)).toEqual([
      "Brief: Monsoon hills — waiting for your review",
      "Main content: Cool hills this monsoon — waiting for your review",
      "Channel version: Instagram feed post — waiting for your review",
    ]);
  });

  it("shows nothing to someone who may not approve content", () => {
    expect(studioWaiting(lists(), ME, ROLE_PERMISSIONS.marketer!, BASE)).toEqual([]);
    expect(studioWaiting(lists(), ME, ROLE_PERMISSIONS.viewer!, BASE)).toEqual([]);
  });

  it("leaves out what the person wrote or sent on (creator is not the reviewer)", () => {
    const own = lists({
      briefs: [brief({ created_by_id: ME })],
      masters: [master({ submitted_by_id: ME })],
      adaptations: [adaptation({ author_user_id: ME })],
    });
    expect(studioWaiting(own, ME, ROLE_PERMISSIONS.owner!, BASE)).toEqual([]);
  });

  it("keeps their own work when the API says they are the only one who may approve it (ADR-030)", () => {
    const alone = lists({ briefs: [brief({ created_by_id: ME, you_may_self_approve: true })], masters: [], adaptations: [] });
    expect(studioWaiting(alone, ME, ROLE_PERMISSIONS.owner!, BASE)!.map((i) => i.id)).toEqual(["b1"]);
  });

  it("leaves out drafts, decided versions and ones whose checks or AI reviews did not pass", () => {
    const notYet = lists({
      briefs: [brief({ status: "draft" }), brief({ id: "b2", status: "approved" })],
      masters: [master({ checks_passed: false })],
      adaptations: [adaptation({ status: "in_review" })],
    });
    expect(studioWaiting(notYet, ME, ROLE_PERMISSIONS.approver!, BASE)).toEqual([]);
  });

  it("says when nothing could be read, and keeps what could", () => {
    expect(studioWaiting({ briefs: null, masters: null, adaptations: null }, ME, ROLE_PERMISSIONS.approver!, BASE)).toBeNull();
    expect(studioWaiting(lists({ briefs: null, masters: null }), ME, ROLE_PERMISSIONS.approver!, BASE)!.map((i) => i.kind)).toEqual([
      "adaptation",
    ]);
  });
});

describe("planning work and hand posts with the Studio drafts", () => {
  it("lists only strategies and month plans this person may decide", async () => {
    const { planningWaiting } = await import("@/lib/studio-review");
    const rows = [
      { kind: "strategy", id: "s1", title: "Monsoon plan", month: null, you_may_decide: true },
      { kind: "month_kit", id: "k1", title: "", month: "2027-03-01", you_may_decide: true },
      { kind: "month_kit", id: "k2", title: "", month: "2027-04-01", you_may_decide: false },
      { kind: "brief", id: "b1", title: "Taken from the Studio lists", month: null, you_may_decide: true },
    ];
    expect(planningWaiting(rows, "/o/a/b/c").map((i) => [i.label, i.title, i.href])).toEqual([
      ["Strategy", "Monsoon plan", "/o/a/b/c/strategy#strategy-s1"],
      ["Month plan", "March 2027", "/o/a/b/c/calendar/month-plan/k1"],
    ]);
    expect(planningWaiting(null, "/x")).toEqual([]);
  });

  it("counts posts to put up by hand only for those who may post", async () => {
    const { handPostsWaiting, studioWaitingLine } = await import("@/lib/studio-review");
    const pubs = [
      { id: "p1", status: "awaiting_person", channel: "instagram", format: "post" },
      { id: "p2", status: "published", channel: "instagram", format: "post" },
    ];
    const poster = handPostsWaiting(pubs, new Set(["actions.execute"]), "/b");
    expect(poster).toHaveLength(1);
    expect(studioWaitingLine(poster[0]!)).toMatch(/waiting for you to post it$/);
    expect(handPostsWaiting(pubs, new Set<string>(), "/b")).toEqual([]);
  });
});
