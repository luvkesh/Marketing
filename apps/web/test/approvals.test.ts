import { describe, expect, it } from "vitest";

import {
  actionLabel,
  askedBy,
  closedLabel,
  closedMessage,
  closedText,
  contentEntries,
  uniqueEntries,
  decidableBy,
  decidedMessage,
  decidesAnything,
  pauseCover,
  reasonText,
  requestExcerpt,
  requestSummary,
  togetherProblem,
  waitingTile,
  withdrawn,
  statusBadge,
  contentHeading,
  referenceEntries,
  requesterLabel,
  statusFrom,
  tickedApprovals,
  timeLeft,
  whoMayDecide,
  decisionHref,
  decisionKind,
  decisionTitle,
  failureWords,
  LATE_HELD,
  LATE_SENDS,
  outcomeWithPublication,
  platformWords,
  requestPlace,
  technicalEntries,
  withoutPlace,
  type WaitingDecision,
} from "@/lib/approvals";
import { problemState } from "@/lib/form";
import { ROLE_PERMISSIONS } from "@/lib/roles";

describe("approvals helpers", () => {
  it("reads the ticked requests once each and confirms how many were approved", () => {
    const form = new FormData();
    for (const id of ["a", "b", "a", ""]) form.append("approval", id);
    expect(tickedApprovals(form)).toEqual(["a", "b"]);
    expect(tickedApprovals(new FormData())).toEqual([]);
    expect(decidedMessage("together-3")).toBe("3 requests approved. Each can now go ahead exactly as shown.");
    expect(decidedMessage("together-1")).toBe("Approved. It can now go ahead exactly as shown.");
    expect(decidedMessage("together-x")).toBeNull();
    expect(decidedMessage("digest-on")).toMatch(/email on each day/);
    expect(decidedMessage("whatsapp-on")).toMatch(/WhatsApp message on each day/);
    expect(decidedMessage("number-saved")).toMatch(/number is saved/);
    expect(decidedMessage("number-removed")).toMatch(/number is removed/);
  });

  it("shows what is waiting unless another known status is asked for", () => {
    expect(statusFrom(undefined)).toBe("pending");
    expect(statusFrom("void")).toBe("void");
    expect(statusFrom(["rejected", "approved"])).toBe("rejected");
    expect(statusFrom("anything")).toBe("pending");
  });

  it("names actions and requesters", () => {
    expect(actionLabel("content.publish")).toBe("Content publish");
    expect(actionLabel("ads.budget_change")).toBe("Ads budget change");
    expect(requesterLabel("agent", "d6.channel_specialist@1")).toBe("Channel specialist (AI, version 1)");
    expect(requesterLabel("agent", "cmo.planner")).toBe("CMO planner (AI)");
    expect(requesterLabel("user", "0193f0c2-0000-7000-8000-000000000000")).toBe("A person");
  });

  it("counts down in the largest whole unit", () => {
    const now = new Date("2026-12-13T10:00:00Z");
    expect(timeLeft("2026-12-15T10:00:00Z", now)).toBe("Expires in 2 days");
    expect(timeLeft("2026-12-15T09:59:00Z", now)).toBe("Expires in 47 hours");
    expect(timeLeft("2026-12-13T11:00:00Z", now)).toBe("Expires in 1 hour");
    expect(timeLeft("2026-12-13T10:01:30Z", now)).toBe("Expires in 1 minute");
    expect(timeLeft("2026-12-13T10:00:00Z", now)).toBe("Expired");
  });

  it("shows text as written under plain names, lists joined, and references apart", () => {
    expect(contentEntries({ text: "Monsoon fares\nto Goa", media_ids: ["m1"], audience_tags: ["goa", "monsoon"] })).toEqual([
      ["Text", "Monsoon fares\nto Goa"],
      ["Audience tags", "goa, monsoon"],
    ]);
    // A connect names the platform in its payload and its target: shown once (v1-N07).
    expect(
      uniqueEntries([...contentEntries({ platform: "instagram", display_name: "Goa" }), ...contentEntries({ platform: "instagram" })]),
    ).toEqual([
      ["Platform", "Instagram"],
      ["Account name", "Goa"],
    ]);
    expect(contentEntries({ platform: "instagram", spend: { amount_minor: 5000 } })).toEqual([
      ["Platform", "Instagram"],
      ["Spend", '{\n  "amount_minor": 5000\n}'],
    ]);
    expect(
      contentEntries({ format: "post", copy: { text: "The hills are calling. #monsoon" }, media: [], llms_txt: true }),
    ).toEqual([
      ["Format", "Post"],
      ["Text", "The hills are calling. #monsoon"],
      ["Media", "No pictures"],
    ]);
    expect(contentEntries({ fields: { body: "<p>Cool hills.</p><p>Book now</p>" }, structured_data: { "@type": "x" } })).toEqual([
      ["Body", "Cool hills.\nBook now"],
    ]);
    expect(technicalEntries({ fields: { structured_data: {} }, llms_txt: true })).toEqual([
      ["Data for search engines", "Included"],
      ["Page list for AI search (llms.txt)", "Included"],
    ]);
    expect(contentEntries({ platform: "simulated_facebook" })).toEqual([["Platform", "Facebook (simulated)"]]);
    // t4-02: a scheduled email's send time is the date and time in the business's zone.
    expect(contentEntries({ send_at: "2026-12-31T21:30:00+00:00" }, "Asia/Kolkata")).toEqual([
      ["Sends at", "1 Jan 2027, 3:00 am (Kolkata time)"],
    ]);
    expect(contentEntries({ send_until: "2027-01-05" }, "Asia/Kolkata")).toEqual([["Sends until", "5 Jan 2027 (UTC)"]]);
    expect(platformWords("x")).toBe("X");
    expect(referenceEntries({ publication_id: "p1" }, { publication_id: "p1" })).toEqual([["Publication reference", "p1"]]);
    expect(referenceEntries({ text: "x", publication_id: "p1", content_hash: "ab" }, { integration_account_id: "a1" })).toEqual([
      ["Publication reference", "p1"],
      ["Content check code", "ab"],
      ["Integration account reference", "a1"],
    ]);
  });

  it("says why a request waits in plain words", () => {
    expect(reasonText({ code: "approval_required", message: "L3: needs a named-role approval" })).toBe(
      "Your autonomy setting asks a person to approve this before it goes ahead.",
    );
    expect(reasonText({ code: "over_soft_budget", message: "passes soft budget 0193f0c2 and needs an approval" })).toBe(
      "It goes past one of your soft budget limits, so a person approves it.",
    );
    expect(reasonText({ code: "rule:0193", message: "Offers over 30% off" })).toBe("One of your rules asks for a yes: Offers over 30% off");
    expect(reasonText({ code: "new_code", message: "something new" })).toBe("Something new");
    expect(whoMayDecide("approvals.decide")).toBe("Your Super Admin, admins and approvers");
    expect(whoMayDecide("audit.read")).toBe("Your Super Admin, admins, approvers and analysts");
    expect(whoMayDecide("org.export")).toBe("Your Super Admin");
  });

  it("names the person who asked from the team", () => {
    const members = [{ user_id: "u-2", name: "Asha Rao", email: "asha@example.test" }, { user_id: "u-3", name: " ", email: "dev@example.test" }];
    const by = (ref: string, type = "user") => askedBy({ requester_type: type, requester_ref: ref }, "u-1", members);
    expect(by("u-1")).toBe("You");
    expect(by("u-2")).toBe("Asha Rao");
    expect(by("u-3")).toBe("dev@example.test");
    expect(by("u-9")).toBe("A person");
    expect(by("d6.channel_specialist@1", "agent")).toBe("Channel specialist (AI, version 1)");
  });

  it("confirms only known decisions", () => {
    expect(decidedMessage("approved")).toMatch(/^Approved/);
    expect(decidedMessage("rejected")).toMatch(/^Rejected/);
    expect(decidedMessage("<script>")).toBeNull();
    expect(decidedMessage(undefined)).toBeNull();
  });

  it("explains refusals a person can act on", () => {
    const own = problemState({ status: 403, code: "requester_cannot_approve", title: "Forbidden" });
    expect(own.error).toBe("You asked for this action, so someone else must approve it.");
    const late = problemState({ status: 409, code: "approval_expired", title: "Conflict" });
    expect(late.error).toBe("This request expired. The action needs a new request.");
  });
});

describe("what became of an approved request", () => {
  const when = () => "19 Dec 2026, 10:00 pm";
  const base = { finished_at: null, platform_ref: null, detail: null };
  it("says done only when it was confirmed", async () => {
    const { outcomeText } = await import("@/lib/approvals");
    expect(outcomeText({ ...base, state: "waiting" }, when).text).toMatch(/^Not carried out yet/);
    expect(outcomeText({ ...base, state: "waiting" }, when, "integration.connect").text).toMatch(/Press Connect again/);
    expect(outcomeText({ ...base, state: "done", finished_at: "2026-12-19T16:30:00Z" }, when).text).toBe(
      "Done on 19 Dec 2026, 10:00 pm, and confirmed where it went out.",
    );
    expect(outcomeText({ ...base, state: "done_unverified" }, when).tone).toBe("warning");
    expect(outcomeText({ ...base, state: "failed", detail: "rate limited" }, when).text).toBe(
      "It did not go through: the platform answered “rate limited”.",
    );
  });
  it("links only to a web address", async () => {
    const { outcomeLink } = await import("@/lib/approvals");
    expect(outcomeLink({ ...base, state: "done", platform_ref: "https://example.com/p/1" })).toBe("https://example.com/p/1");
    expect(outcomeLink({ ...base, state: "done", platform_ref: "urn:li:share:1" })).toBeNull();
    expect(outcomeLink({ ...base, state: "done", platform_ref: "javascript:alert(1)" })).toBeNull();
  });
});

describe("approving your own request when nobody else can (ADR-030)", () => {
  it("reads the tick only when it is given", async () => {
    const { selfApproveTicked } = await import("@/lib/approvals");
    const ticked = new FormData();
    ticked.set("self_approve", "yes");
    expect(selfApproveTicked(ticked)).toBe(true);
    expect(selfApproveTicked(new FormData())).toBe(false);
  });

  it("explains the refusal when someone else can approve", () => {
    const refused = problemState({ status: 403, code: "other_approver_exists", title: "Forbidden" });
    expect(refused.error).toBe("Someone else on your team can approve this now, so they decide it.");
  });

  it("names the business's own roles and never tells the Super Admin about their Super Admin", () => {
    const roles = [
      { name: "Everything allowed", permissions: ["approvals.decide", "audit.read"], status: "active" },
      { name: "Writer", permissions: ["creative.write"], status: "active" },
      { name: "Old", permissions: ["approvals.decide"], status: "archived" },
    ];
    expect(whoMayDecide("approvals.decide", { roles })).toBe(
      "Your Super Admin, admins, approvers and people with the “Everything allowed” role",
    );
    expect(whoMayDecide("approvals.decide", { reader: "owner" })).toBe("You, admins and approvers");
    expect(whoMayDecide("org.export", { reader: "owner" })).toBe("You");
    expect(whoMayDecide("org.export", { roles })).toBe("Your Super Admin");
  });

  it("counts only the requests this person may decide", () => {
    const req = (ref: string, permission = "approvals.decide", self = false) => ({
      required_permission: permission,
      you_may_self_approve: self,
      action_request: { requester_type: ref.startsWith("d") ? "agent" : "user", requester_ref: ref },
    });
    const waiting = [req("d6.channel_specialist@1"), req("u-1"), req("u-1", "approvals.decide", true), req("u-2")];
    expect(decidableBy(waiting, "u-1", ROLE_PERMISSIONS.approver!)).toHaveLength(3);
    expect(decidableBy(waiting, "u-1", ROLE_PERMISSIONS.viewer!)).toEqual([waiting[2]]);
    expect(decidableBy(waiting, "u-9", ROLE_PERMISSIONS.marketer!)).toEqual([]);
    expect(decidesAnything(ROLE_PERMISSIONS.viewer!)).toBe(false);
    expect(decidesAnything(ROLE_PERMISSIONS.marketer!)).toBe(false);
    expect(decidesAnything(new Set(["content.approve"]))).toBe(true);
  });

  it("does not say an approval goes ahead now while a pause holds it back", () => {
    expect(pauseCover({ key: "pause.on" })).toBe("none");
    expect(pauseCover({ key: "pause.org" })).toBe("all");
    expect(pauseCover({ key: "pause.partly.one" })).toBe("some");
    expect(decidedMessage("approved", "all")).toBe("Approved. It goes ahead once the pause is lifted.");
    expect(decidedMessage("together-2", "all")).toBe("2 requests approved. Each goes ahead once the pause is lifted.");
    expect(decidedMessage("approved", "some")).toMatch(/unless a pause covers it/);
    expect(decidedMessage("approved")).toBe("Approved. It can now go ahead exactly as shown.");
  });
});

describe("closed requests", () => {
  const members = [{ user_id: "u-2", name: "Asha", email: "asha@example.test" }];
  const request = { requester_type: "user", requester_ref: "u-1" };
  const when = (iso: string) => iso.slice(0, 10);

  it("says who decided, and calls the asker's own no a withdrawal", () => {
    const approved = { status: "approved", decided_by: "u-2", decided_at: "2026-12-22T10:00:00Z", action_request: request };
    expect(closedLabel(approved)).toBe("Approved");
    expect(closedText(approved, when, "u-1", members)).toBe("2026-12-22, by Asha");
    const mine = { ...approved, status: "rejected", decided_by: "u-1" };
    expect(withdrawn(mine)).toBe(true);
    expect(closedLabel(mine)).toBe("Withdrawn");
    expect(closedText(mine, when, "u-1", members)).toBe("2026-12-22, by you");
    const expired = { ...approved, status: "expired", decided_by: null };
    expect(closedLabel(expired)).toBe("Expired");
    expect(closedText(expired, when, "u-1", members)).toBe("2026-12-22");
  });

  it("does not call an expired or void request decided", () => {
    expect(requestSummary("expired", false, false)).toBe("One request from your AI team. It expired before anyone decided.");
    expect(requestSummary("void", true, false)).toContain("no longer valid");
    expect(requestSummary("rejected", true, true)).toBe("One request from your team, withdrawn by the person who asked.");
    expect(requestSummary("approved", false, false)).toBe("One request from your AI team, already decided.");
  });

  it("explains a decision that came too late", () => {
    expect(closedMessage("approval_expired")).toContain("expired");
    expect(closedMessage("approval_void")).toContain("no longer valid");
    expect(closedMessage("already_decided")).toContain("Someone else decided");
    expect(closedMessage("other")).toBeNull();
    expect(decidedMessage("withdrawn")).toBe("Withdrawn. It will not go ahead.");
  });

  it("names the request that stopped approving several at once", () => {
    expect(togetherProblem("Someone already decided this.", "Publish content: Monsoon fares")).toBe(
      "The problem is “Publish content: Monsoon fares”. Someone already decided this. Nothing was approved. Untick it and try again.",
    );
    expect(togetherProblem("Some fields are not valid.", null)).toBe(
      "Some fields are not valid. Nothing was approved. Untick it and try again.",
    );
  });
});

describe("Home's approvals tile", () => {
  const ask = (id: string, ref: string, extra: { you_may_self_approve?: boolean } = {}) => ({
    id,
    ...extra,
    action_request: { requester_type: "user", requester_ref: ref, action_type: "content.publish", payload: { text: id } },
  });
  const waiting = [ask("a", "u-2"), ask("b", "u-1"), ask("c", "u-1", { you_may_self_approve: true })];

  it("says 'waiting for you' only to someone who may decide, and only for what they may decide", () => {
    const mine = waitingTile(waiting, true, "u-1");
    expect(mine.label).toBe("Waiting for you");
    expect(mine.shown.map((a) => a.id)).toEqual(["a", "c"]);
    expect(mine.others).toBe(1);
    const viewer = waitingTile(waiting, false, "u-3");
    expect(viewer.label).toBe("Waiting for approval");
    expect(viewer.shown).toHaveLength(3);
    expect(viewer.note).toBe("requests wait for an approver");
  });

  const work = (over: Partial<WaitingDecision>): WaitingDecision => ({
    kind: "brief",
    id: "w-1",
    title: "Monsoon guide",
    version: 1,
    channel: "instagram",
    format: "post",
    month: null,
    brief_id: "w-1",
    master_content_id: null,
    since: "2026-12-20T10:00:00Z",
    yours: false,
    you_may_decide: true,
    you_may_self_approve: false,
    ...over,
  });

  it("counts Studio and planning work and hand posts, never the person's own work for them", () => {
    const decisions = [
      work({ id: "brief" }),
      work({ id: "own", yours: true, you_may_decide: false }),
      work({ id: "solo", yours: true, you_may_decide: true, you_may_self_approve: true }),
    ];
    const tile = waitingTile([], true, "u-1", { decisions, handPosts: 1 });
    expect(tile.label).toBe("Waiting for you");
    expect(tile.decisions.map((w) => w.id)).toEqual(["brief", "solo"]);
    expect(tile.total).toBe(3);
    expect(tile.others).toBe(1);
    expect(tile.note).toBe("things wait for you");
    // Nothing at all: all clear.
    expect(waitingTile([], true, "u-1", { decisions: [work({ yours: true, you_may_decide: false })] }).total).toBe(0);
    // Someone who may not decide requests still sees the brief they may approve, not the team's requests as theirs.
    const marketer = waitingTile(waiting, false, "u-3", { decisions: [work({})] });
    expect(marketer.label).toBe("Waiting for you");
    expect(marketer.shown).toEqual([]);
    expect(marketer.team).toBe(3);
    expect(marketer.total).toBe(1);
  });

  it("names Studio and planning work and links to where it is decided", () => {
    const base = "/o/o1/b/b1";
    expect(decisionKind(work({ kind: "channel_adaptation" }))).toBe("Channel version for Instagram post");
    expect(decisionKind(work({ kind: "master_content", version: 2 }))).toBe("Main version 2");
    expect(decisionHref(work({ kind: "brief", id: "b9" }), base)).toBe(`${base}/studio/briefs/b9`);
    expect(decisionHref(work({ kind: "master_content", id: "m9" }), base)).toBe(`${base}/studio/content/m9`);
    expect(decisionHref(work({ kind: "channel_adaptation", id: "a9" }), base)).toBe(`${base}/studio/adaptations/a9`);
    expect(decisionHref(work({ kind: "strategy", id: "s9" }), base)).toBe(`${base}/strategy#strategy-s9`);
    expect(decisionHref(work({ kind: "month_kit", id: "k9" }), base)).toBe(`${base}/calendar/month-plan/k9`);
    expect(decisionTitle(work({ kind: "month_kit", title: "", month: "2027-03-01" }))).toBe("March 2027");
  });

  it("tells requests of one kind apart by their first words", () => {
    expect(requestExcerpt({ text: "  Monsoon\n fares to Goa " })).toBe("Monsoon fares to Goa");
    expect(requestExcerpt({ title: "Title first", text: "body" })).toBe("Title first");
    expect(requestExcerpt({ text: "word ".repeat(20) }, 10)).toBe("word word…");
    expect(requestExcerpt({ budget_minor: 5 })).toBeNull();
  });
});

describe("a closed request's badge and heading", () => {
  const request = { requester_type: "user", requester_ref: "u1" };
  it("badges a withdrawn request Withdrawn, in a neutral tone", () => {
    expect(statusBadge({ status: "rejected", decided_by: "u1", action_request: request })).toEqual({ label: "Withdrawn", tone: "neutral" });
    expect(statusBadge({ status: "rejected", decided_by: "u2", action_request: request })).toEqual({ label: "Rejected", tone: "danger" });
    expect(statusBadge({ status: "pending", decided_by: null, action_request: request })).toEqual({ label: "Waiting", tone: "warning" });
  });
  it("says what was asked for once the request is closed", () => {
    expect(contentHeading("pending")).toBe("What you are approving");
    expect(contentHeading("approved")).toBe("What was asked for");
  });
});

describe("where a request goes and what became of it", () => {
  const when = (iso: string) => `at ${iso}`;
  const target = { publication_id: "p1", integration_account_id: "a1", platform: "x" };
  const accounts = [{ id: "a1", display_name: "X practice", platform: "x" }];

  it("names the account and the planned time instead of references", () => {
    const pubs = [{ id: "p1", scheduled_at: "2026-12-23T04:30:00Z", status: "scheduled" }];
    expect(requestPlace(target, accounts, pubs, when)).toEqual([
      ["Account", "X practice (X)"],
      ["Now goes out", "at 2026-12-23T04:30:00Z"],
    ]);
    expect(requestPlace(target, [], [], when)).toEqual([]);
    expect(withoutPlace(target, true)).toEqual({ publication_id: "p1", integration_account_id: "a1" });
  });

  it("shows the time the request was for, and the post's new time when it moved (r2-N2)", () => {
    const pubs = [{ id: "p1", scheduled_at: "2026-12-22T19:31:00Z", status: "published" }];
    const asked = { ...target, scheduled_at: "2026-12-22T19:27:00+00:00" };
    expect(requestPlace(asked, accounts, pubs, when)).toEqual([
      ["Account", "X practice (X)"],
      ["Goes out", "at 2026-12-22T19:27:00+00:00"],
      ["Now goes out", "at 2026-12-22T19:31:00Z"],
    ]);
    const same = { ...target, scheduled_at: "2026-12-22T19:31:00+00:00" };
    expect(requestPlace(same, accounts, pubs, when).map(([k]) => k)).toEqual(["Account", "Goes out"]);
    expect(withoutPlace(asked, false)).toEqual({ publication_id: "p1", integration_account_id: "a1", platform: "x" });
  });

  it("warns when a waiting post's time has passed, and says what approving does (t1-03, t3-01)", () => {
    const now = new Date("2026-12-26T14:30:00Z");
    const waiting = (scheduled: string, sendBy: string) => [
      { id: "p1", scheduled_at: scheduled, status: "awaiting_approval", send_by: sendBy },
    ];
    // Within the late limit: it goes out at once.
    const soon = requestPlace(target, accounts, waiting("2026-12-26T12:00:00Z", "2026-12-26T18:00:00Z"), when, now);
    expect(soon.at(-1)).toEqual(["Its time has passed", LATE_SENDS]);
    expect(LATE_SENDS).toBe("It goes out as soon as you approve.");
    // Past it: it will be held for a new time.
    const stale = requestPlace(target, accounts, waiting("2026-12-25T03:30:00Z", "2026-12-25T09:30:00Z"), when, now);
    expect(stale.at(-1)).toEqual(["Its time has passed", LATE_HELD]);
    expect(LATE_HELD).toBe("It will be held for a new time.");
    // Still ahead, already decided, or no clock given: no warning.
    const ahead = requestPlace(target, accounts, waiting("2026-12-27T03:30:00Z", "2026-12-27T09:30:00Z"), when, now);
    expect(ahead.map(([k]) => k)).not.toContain("Its time has passed");
    const out = [{ id: "p1", scheduled_at: "2026-12-25T03:30:00Z", status: "published" }];
    expect(requestPlace(target, accounts, out, when, now).map(([k]) => k)).not.toContain("Its time has passed");
    expect(requestPlace(target, accounts, waiting("2026-12-25T03:30:00Z", "x"), when).map(([k]) => k)).not.toContain(
      "Its time has passed",
    );
  });

  it("names the time a WhatsApp reply must be sent by (t3-02)", () => {
    const reply = { comment_id: "c1", integration_account_id: "a1", platform: "x", send_by: "2026-12-25T10:00:00+00:00" };
    const place = requestPlace(reply, accounts, [], when);
    expect(place.at(-1)).toEqual(["Must be sent by", "at 2026-12-25T10:00:00+00:00 (24 hours after the customer's last message)"]);
    expect(withoutPlace(reply, true)).toEqual({ comment_id: "c1", integration_account_id: "a1" });
  });

  it("says a second request after a lost answer is a resend (r2-N3)", () => {
    const resent = { ...target, scheduled_at: "2026-12-22T19:27:00+00:00", resend: "lost_answer_not_found" };
    const place = requestPlace(resent, accounts, [], when);
    expect(place.at(-1)?.[0]).toBe("Why it is asked again");
    expect(place.at(-1)?.[1]).toContain("This is a resend");
    expect(withoutPlace(resent, true)).toEqual({ publication_id: "p1", integration_account_id: "a1" });
  });

  it("says a post went out on a later try instead of 'being checked' for ever", () => {
    const lost = { state: "unknown" as const, finished_at: "2026-12-22T18:02:00Z", platform_ref: null, detail: null };
    const out = [{ id: "p1", scheduled_at: "x", status: "published", published_at: "2026-12-22T18:12:00Z" }];
    const later = outcomeWithPublication(lost, target, out, when);
    expect(later.label).toBe("Went out later");
    expect(later.text).toContain("The post went out on at 2026-12-22T18:12:00Z");
    expect(outcomeWithPublication(lost, target, [], when).label).toBe("Not known");
    expect(failureWords("simulated rejection")).toContain("simulated account turned it down on purpose");
  });
});

describe("approval cards in plain words", () => {
  it("shows a broadcast's spend, category, language and audience in words, not JSON or codes", async () => {
    const { contentEntries, isDemoRequest, platformName } = await import("@/lib/approvals");
    const entries = new Map(
      contentEntries({
        template_name: "monsoon_sale",
        category: "MARKETING",
        language: "en",
        audience_tags: [],
        recipients: 1,
        send_until: "2026-12-23T10:00:00+00:00",
        spend: { currency: "INR", last_day: "2027-01-22", first_day: "2026-12-22", time_zone: "UTC", total_minor: 389 },
        platform: "simulated_whatsapp",
      }),
    );
    expect(entries.get("Spend")).toBe("At most ₹3.89 (22 Dec 2026 to 22 Jan 2027, days in UTC)");
    expect(entries.get("Category")).toBe("Marketing");
    expect(entries.get("Language")).toBe("English");
    expect(entries.get("Audience tags")).toBe("Everyone who agreed to hear from you");
    expect(entries.get("People it goes to")).toBe("1 person");
    expect(entries.get("Sends until")).toBe("23 Dec 2026, 10:00 am (UTC)");
    expect(entries.get("Platform")).toBe("WhatsApp (simulated)");
    expect(platformName("simulated_google_business")).toBe("Google (your business listing) (simulated)");
    expect(isDemoRequest({ payload: {}, target_ref: { platform: "simulated_whatsapp" } })).toBe(true);
    expect(isDemoRequest({ payload: {}, target_ref: { platform: "whatsapp" } })).toBe(false);
  });

  it("warns on a broadcast when someone in it may have asked to stop (W2-2), and names UTC days (W2-11)", async () => {
    const { contentEntries } = await import("@/lib/approvals");
    const entries = new Map(contentEntries({ recipients: 3, held_for_stop: 1, send_until: "2026-12-23" }));
    expect(entries.get("May have asked to stop")).toMatch(/^1 person of them: a message that may ask to stop waits/);
    expect(entries.get("Sends until")).toBe("23 Dec 2026 (UTC)");
    expect(new Map(contentEntries({ recipients: 3 })).has("May have asked to stop")).toBe(false);
  });

  it("shows a review reply's stars and flags in words, and tells its references apart", async () => {
    const { contentEntries, referenceEntries } = await import("@/lib/approvals");
    expect(contentEntries({ rating: 1, flags: ["complaint", "urgent", "needs_reply"], text: "Sorry" })).toEqual([
      ["Rating", "1 of 5 stars"],
      ["Flags", "Complaint, Needs a person, Waiting for a reply"],
      ["Text", "Sorry"],
    ]);
    const labels = referenceEntries({ review_ref: "rv_c5f6" }, { review_id: "u1" }).map(([k]) => k);
    expect(labels).toEqual(["Review on the platform", "Review reference"]);
  });

  it("links a reply or broadcast request to what it acts on, and names a withdrawal's reason", async () => {
    const { commentLabel, requestLink } = await import("@/lib/approvals");
    const reply = { action_type: "whatsapp.reply", payload: { reply_id: "r1" }, target_ref: { comment_id: "c1" } };
    expect(requestLink("/b", reply)).toEqual({ href: "/b/community#comment-c1", label: "Open the message it answers" });
    const review = { action_type: "community.review_reply", payload: {}, target_ref: { review_id: "v1" } };
    expect(requestLink("/b", review)?.href).toBe("/b/reviews#review-v1");
    const broadcast = { action_type: "whatsapp.broadcast", payload: { whatsapp_broadcast_id: "w1" }, target_ref: {} };
    expect(requestLink("/b", broadcast)?.href).toBe("/b/whatsapp/broadcasts/w1");
    expect(requestLink("/b", { action_type: "content.publish", payload: {}, target_ref: {} })).toBeNull();
    const asker = { requester_type: "user", requester_ref: "u1" };
    expect(commentLabel({ status: "rejected", decided_by: "u1", action_request: asker })).toBe("Why it was withdrawn");
    expect(commentLabel({ status: "rejected", decided_by: "u2", action_request: asker })).toBe("Why it was rejected");
  });
});
