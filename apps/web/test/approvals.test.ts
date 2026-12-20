import { describe, expect, it } from "vitest";

import {
  actionLabel,
  contentEntries,
  decidedMessage,
  requesterLabel,
  statusFrom,
  tickedApprovals,
  timeLeft,
} from "@/lib/approvals";
import { problemState } from "@/lib/form";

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

  it("shows text as written and anything else as JSON", () => {
    expect(contentEntries({ text: "Monsoon fares\nto Goa", media_ids: ["m1"] })).toEqual([
      ["text", "Monsoon fares\nto Goa"],
      ["media ids", '[\n  "m1"\n]'],
    ]);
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
