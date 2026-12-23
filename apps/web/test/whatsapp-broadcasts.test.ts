import { describe, expect, it } from "vitest";

import {
  broadcastable,
  broadcastDone,
  broadcastStatus,
  costLine,
  countedNote,
  deliveryParts,
  messageCost,
  metaError,
  outcomeOf,
  skipNote,
  type BroadcastCost,
} from "@/lib/whatsapp-broadcasts";

const counts = { pending: 0, sending: 0, sent: 4, failed: 0, unknown: 1, skipped: 1 };
const delivery = {
  delivered: 3,
  read: 2,
  failed: 1,
  waiting: 1,
  charged: 3,
  free: 0,
  unpriced: 0,
  cost_minor: 259,
  opted_out: 1,
  stopped: 0,
};

const cost = (fields: Partial<BroadcastCost>): BroadcastCost => ({
  held: { amount_minor: 432, currency: "INR", classification: "estimated", reason: null },
  charged: { amount_minor: 259, currency: "INR", classification: "calculated", reason: null },
  counted: { amount_minor: 346, currency: "INR", classification: "estimated", reason: null },
  final: false,
  open: 1,
  unpriced: 0,
  ...fields,
});

describe("whatsapp broadcasts", () => {
  it("broadcasts only templates made here and approved by Meta", () => {
    expect(broadcastable({ adaptation_id: "a", status: "approved", category: "MARKETING" })).toBe(true);
    expect(broadcastable({ adaptation_id: null, status: "approved", category: "MARKETING" })).toBe(false);
    expect(broadcastable({ adaptation_id: "a", status: "pending", category: "UTILITY" })).toBe(false);
    expect(broadcastable({ adaptation_id: "a", status: "approved", category: "AUTHENTICATION" })).toBe(false);
  });

  it("says each status in plain words", () => {
    expect(broadcastStatus("awaiting_approval").label).toBe("Waiting for approval");
    expect(broadcastStatus("failed")).toEqual({ label: "Not sent", tone: "danger" });
    expect(broadcastStatus("something")).toEqual({ label: "something", tone: "neutral" });
  });

  it("counts what became of the messages, only the parts with messages", () => {
    // Each message once, at its furthest stage (t4-3): 2 read + 1 delivered + 1 no report + 1 lost = the 5 taken.
    expect(deliveryParts(counts, delivery).map((p) => `${p.n} ${p.label}`)).toEqual([
      "2 read",
      "1 delivered (not read)",
      "1 sent (no report yet)",
      "1 not delivered",
      "1 skipped (opted out)",
    ]);
    // Each message once: a 131050 failure is inside "not delivered", an opt-out skip inside "skipped".
    const mixed = { ...counts, failed: 1, skipped: 3 };
    expect(deliveryParts(mixed, { ...delivery, opted_out: 3, stopped: 1 }).map((p) => `${p.n} ${p.label}`)).toEqual([
      "2 read",
      "1 delivered (not read)",
      "1 sent (no report yet)",
      "2 not delivered (1 stopped your marketing)",
      "3 skipped (2 opted out)",
    ]);
    // Tester's case: 3 people, 2 sent, 1 skipped because she opted out while it waited.
    expect(
      deliveryParts({ pending: 0, sending: 0, sent: 2, failed: 0, unknown: 0, skipped: 1 }, { ...delivery, delivered: 0, read: 0, failed: 0, opted_out: 1, stopped: 0 }).map(
        (p) => `${p.n} ${p.label}`,
      ),
    ).toEqual(["2 sent", "1 skipped (opted out)"]);
    // W2 (t4-3 again): 2 people, one delivered and one skipped, add up to 2, not 3.
    expect(
      deliveryParts({ pending: 0, sending: 0, sent: 1, failed: 0, unknown: 0, skipped: 1 }, { ...delivery, delivered: 1, read: 0, failed: 0, opted_out: 1, stopped: 0 }).map(
        (p) => `${p.n} ${p.label}`,
      ),
    ).toEqual(["1 delivered", "1 skipped (opted out)"]);
    expect(deliveryParts({ ...counts, sent: 0, unknown: 0, pending: 2, skipped: 0 }, null).map((p) => `${p.n} ${p.label}`)).toEqual([
      "0 sent",
      "2 not sent yet",
    ]);
    // A cancelled broadcast: everyone not reached yet is skipped, and the line says so.
    expect(deliveryParts({ pending: 0, sending: 0, sent: 0, failed: 0, unknown: 0, skipped: 5 }, null).map((p) => `${p.n} ${p.label}`)).toEqual([
      "0 sent",
      "5 skipped",
    ]);
    expect(deliveryParts(null, null)).toEqual([]);
  });

  it("says every amount with how it is known, and never shows a missing one as zero", () => {
    expect(costLine({ amount_minor: 432, currency: "INR", classification: "estimated", reason: null })).toBe(
      "₹4.32 (most it can be)",
    );
    expect(costLine({ amount_minor: 259, currency: "INR", classification: "calculated", reason: null })).toBe(
      "₹2.59 (from Meta's reports and rates)",
    );
    expect(
      costLine({ amount_minor: null, currency: "INR", classification: "unavailable", reason: "1 delivered without a confirmed rate" }),
    ).toBe("Not known yet: 1 delivered without a confirmed rate");
  });

  it("explains what the budgets count", () => {
    expect(countedNote(cost({}))).toBe(
      "1 message may still be delivered and charged; the budgets count the most it can cost until then.",
    );
    expect(countedNote(cost({ final: true, open: 0 }))).toBe("Final: the budgets now count what Meta charged.");
    expect(countedNote(cost({ final: true, open: 0, unpriced: 2 }))).toContain("2 delivered messages have no confirmed rate");
  });

  it("says what the Action Gateway decided", () => {
    expect(outcomeOf({ status: "queued", reason: null, recipient_count: 3 })).toEqual({
      tone: "success",
      text: "Queued for 3 people. It goes out in batches.",
    });
    expect(outcomeOf({ status: "awaiting_approval", reason: null, recipient_count: 3 }).tone).toBe("warning");
    expect(outcomeOf({ status: "failed", reason: "Your controls stopped it: no INR budget", recipient_count: 3 })).toEqual({
      tone: "danger",
      text: "Your controls stopped it: no INR budget",
    });
    // Refused: it stays a draft with the reason, and the send form says why.
    expect(outcomeOf({ status: "draft", reason: "No budget in INR covers it yet.", recipient_count: 0 })).toEqual({
      tone: "danger",
      text: "No budget in INR covers it yet.",
    });
  });

  it("says Meta's errors in plain words, without the code", () => {
    expect(metaError("(131049) This message was not delivered to maintain healthy ecosystem engagement.")).toBe(
      "WhatsApp held it back: this person has had many business messages lately. Try again in a few days.",
    );
    expect(metaError("(132001) Template name does not exist in the translation")).toMatch(/could not find the template/);
    expect(metaError("(999999) Something new")).toBe("Something new");
    expect(metaError("(999999)")).toBe("WhatsApp could not deliver it.");
    expect(metaError("Refused: rate limit")).toBe("Refused: rate limit");
    expect(metaError(null)).toBeNull();
    expect(metaError("")).toBeNull();
  });

  it("says what Cancel did once the cancel card has gone, only while it is true", () => {
    expect(broadcastDone("discarded", "cancelled")?.text).toBe("Draft cancelled. It will not be sent.");
    expect(broadcastDone(["cancelled"], "cancelled")?.text).toMatch(/^Cancelled/);
    expect(broadcastDone("finished", "sent")).toEqual({
      tone: "info",
      text: "This broadcast had already finished, so there was nothing to cancel. Below is where it stands.",
    });
    expect(broadcastDone("finished", "sending")).toBeNull();
    expect(broadcastDone("cancelled", "draft")).toBeNull();
    expect(broadcastDone(undefined, "sent")).toBeNull();
  });

  it("says what each message cost, with Meta's four decimals, and never a missing rate as zero", () => {
    expect(messageCost({ charge_per_thousand: 86310, delivery: "delivered" }, "INR")).toBe("₹0.8631");
    expect(messageCost({ charge_per_thousand: 129450, delivery: "read" }, "INR")).toBe("₹1.2945");
    expect(messageCost({ charge_per_thousand: 0, delivery: "delivered" }, "INR")).toBe("Free");
    expect(messageCost({ charge_per_thousand: null, delivery: "delivered" }, "INR")).toBe("Rate not confirmed");
    expect(messageCost({ charge_per_thousand: null, delivery: null }, "INR")).toBe("");
  });

  it("writes a skip reason as a sentence", () => {
    expect(skipNote("no longer agrees to WhatsApp messages, or the number is suppressed")).toBe(
      "No longer agrees to WhatsApp messages, or the number is suppressed.",
    );
    expect(skipNote("the broadcast was cancelled")).toBe("The broadcast was cancelled.");
    expect(skipNote(null)).toBeNull();
  });
});
