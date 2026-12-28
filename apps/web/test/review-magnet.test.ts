import { describe, expect, it } from "vitest";

import { askReason, delayLabel, gapLabel, messageWords, summaryNumbers } from "@/lib/review-magnet";

describe("Review Magnet words", () => {
  it("leads with asked, waiting and not asked", () => {
    expect(summaryNumbers({ sent: 4, planned: 2, sending: 1, skipped: 3, failed: 1 })).toEqual({ asked: 4, waiting: 3, notAsked: 4 });
    expect(summaryNumbers({})).toEqual({ asked: 0, waiting: 0, notAsked: 0 });
  });

  it("says why someone was not asked in plain words", () => {
    expect(askReason("no_consent")).toBe("they have not agreed to hear from you here");
    expect(askReason("asked_recently")).toBe("they were asked recently");
    expect(askReason("something_new")).toBe("something new");
    expect(askReason(null)).toBeNull();
  });

  it("names the wait and the gap", () => {
    expect(delayLabel(24)).toBe("1 day after the order");
    expect(delayLabel(48)).toBe("2 days after the order");
    expect(gapLabel(0)).toBe("Every order");
  });

  it("shows the words a customer reads, from an email or a template", () => {
    expect(messageWords({ subject: "How was it?", text: "Tell us: https://g.page/r/x/review" })).toBe("How was it?\n\nTell us: https://g.page/r/x/review");
    const template = [
      { type: "BODY", text: "Thanks for your order." },
      { type: "BUTTONS", buttons: [{ text: "Write a review", url: "https://g.page/r/x/review" }] },
    ];
    expect(messageWords(template)).toBe("Thanks for your order.\n\nWrite a review: https://g.page/r/x/review");
  });
});
