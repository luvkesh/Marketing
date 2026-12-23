import { describe, expect, it } from "vitest";

import {
  actionLabel,
  askedBy,
  closedLabel,
  closedMessage,
  closedText,
  contentEntries,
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
    expect(contentEntries({ platform: "instagram", display_name: "Goa" }, { platform: "instagram" })).toEqual([
      ["Platform", "Instagram"],
      ["Account name", "Goa"],
    ]);
    expect(contentEntries({ platform: "instagram", spend: { amount_minor: 5000 } })).toEqual([
      ["Platform", "Instagram"],
      ["Spend", '{\n  "amount_minor": 5000\n}'],
    ]);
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
      "It did not go through: rate limited",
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
