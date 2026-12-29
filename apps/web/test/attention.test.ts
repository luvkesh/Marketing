import { describe, expect, it } from "vitest";

import { attentionItems } from "@/lib/attention";

describe("attentionItems", () => {
  it("lists what waits on a person, with the API's reasons and where to act", () => {
    const items = attentionItems(
      [
        { status: "held", reason: "The Simulated Instagram sign-in expired: reconnect it, then reschedule." },
        { status: "held", reason: null },
        { status: "failed", reason: "The platform refused it: simulated rejection" },
        { status: "scheduled", reason: null },
        { status: "awaiting_person", reason: null },
      ],
      [
        { id: "a1", display_name: "Main page", platform: "simulated_instagram", status: "expired" },
        { id: "a2", display_name: "Other", platform: "simulated_x", status: "connected" },
      ],
      "/o/1/b/2",
    );
    expect(items.map((i) => i.text)).toEqual([
      "2 publications are held: The Simulated Instagram sign-in expired: reconnect it, then reschedule.",
      "1 publication failed: The platform refused it: simulated rejection",
      "1 post waits for a person to post by hand.",
      "The Main page (Simulated Instagram) sign-in expired: reconnect it, then reschedule what it held.",
    ]);
    expect(items.map((i) => i.href)).toEqual([
      "/o/1/b/2/studio/publishing",
      "/o/1/b/2/studio/publishing",
      "/o/1/b/2/studio/publishing",
      "/o/1/b/2/integrations",
    ]);
    // Tags in sentence case, the Publishing page's own words (t4-10).
    expect(items.map((i) => i.label)).toEqual(["Held", "Failed", "To post by hand", "Sign-in expired"]);
    expect(attentionItems([{ status: "unknown" }], [], "/b")[0]?.label).toBe("Outcome unknown");
  });

  it("leaves out a failure that was scheduled again on the same account", () => {
    const failed = {
      id: "f",
      status: "failed",
      reason: "The platform refused it.",
      adaptation_id: "ad",
      integration_account_id: "acc",
      created_at: "2027-01-01T10:00:00Z",
    };
    const again = { ...failed, id: "g", status: "published", reason: null, created_at: "2027-01-01T11:00:00Z" };
    expect(attentionItems([failed, again], [], "/b")).toEqual([]);
    expect(attentionItems([failed], [], "/b").map((i) => i.key)).toEqual(["failed"]);
  });

  it("counts everything the Inbox has for a person, without claiming why", () => {
    const items = attentionItems([], [], "/b", { "comment:needs_person": 2, comment: 7 });
    expect(items).toEqual([
      {
        key: "needs_person",
        label: "needs a person",
        text: "2 comments need a person.",
        href: "/b/community?status=escalated",
        tone: "danger",
      },
    ]);
    // A private message (WhatsApp's, handed over by the sales assistant) is not called a comment.
    expect(attentionItems([], [], "/b", { "message:needs_person": 1 })[0]?.text).toBe("1 private message needs a person.");
    // An urgent review reaches Home too, and the link opens the Inbox.
    const mixed = attentionItems([], [], "/b", { "comment:needs_person": 3, "review:needs_person": 1 })[0];
    expect(mixed?.text).toBe("3 comments and 1 review need a person.");
    expect(mixed?.href).toBe("/b/inbox?urgency=needs_person");
  });

  it("puts hard budgets the reported spend reached first, linked to the budget", () => {
    const stop = {
      id: "s1",
      budget_id: "b1",
      budget_name: "Paid media",
      window_end: "2027-02-01",
      currency: "INR",
      limit_minor: 5_000_000,
      spent_minor: 5_231_000,
      paused: 2,
      failed: 1,
      settled_at: "2027-01-10T10:00:00Z",
    };
    const items = attentionItems([{ status: "failed", reason: "x" }], [], "/b", undefined, [], [
      stop,
      { ...stop, id: "s2", paused: 0, failed: 0, settled_at: null },
    ]);
    expect(items.slice(0, 2)).toEqual([
      {
        key: "stop-s1",
        label: "Budget spent",
        text: "The hard budget Paid media is spent until 31 Jan (₹52,310.00 of ₹50,000.00). 2 campaigns paused, 1 could not be. They stay paused until you raise the budget and then resume each one.",
        href: "/b/budgets/b1",
        tone: "danger",
      },
      {
        key: "stop-s2",
        label: "Budget spent",
        text: "The hard budget Paid media is spent until 31 Jan (₹52,310.00 of ₹50,000.00). Its campaigns are being paused. They stay paused until you raise the budget and then resume each one.",
        href: "/b/budgets/b1",
        tone: "danger",
      },
    ]);
    expect(items[2]?.key).not.toMatch(/^stop-/);
    // Once a budget no longer holds them, Home says they wait for a resume, not that they restart.
    const lifted = attentionItems([], [], "/b", undefined, [], [], 2);
    expect(lifted).toEqual([
      {
        key: "budget-lifted",
        label: "can resume",
        text: "2 campaigns a hard budget paused are no longer held by it. They stay paused until you resume each one with a decision.",
        href: "/b/ads",
        tone: "warning",
      },
    ]);
    expect(attentionItems([], [], "/b", undefined, [], [{ ...stop, paused: 0, failed: 0 }])[0]?.text).toMatch(
      /No campaign under it was running\.$/,
    );
  });

  it("is empty when nothing waits", () => {
    expect(attentionItems([{ status: "published" }], [], "/b", { "comment:needs_person": 0, comment: 3 })).toEqual([]);
  });
});
