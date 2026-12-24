import { describe, expect, it } from "vitest";

import { limitClash, limitSetMessage, quotaNote, quotaState } from "@/lib/cost-limits";

describe("limitClash", () => {
  it("refuses a monthly limit below the daily one", () => {
    expect(limitClash("month", 50, 500)).toBe(
      "The monthly limit can't be below the daily limit ($5.00). Lower the daily limit first.",
    );
    expect(limitClash("day", 600, 500)).toBe(
      "The daily limit can't be above the monthly limit ($5.00). Raise the monthly limit first.",
    );
  });

  it("lets limits that fit, and 0 (the AI off), through", () => {
    expect(limitClash("month", 5000, 500)).toBeNull();
    expect(limitClash("month", 0, 500)).toBeNull();
    expect(limitClash("day", 500, 0)).toBeNull();
    expect(limitClash("day", 500, undefined)).toBeNull();
  });
});

describe("quotaState", () => {
  it("says a limit of 0 turns the AI off, not that the limit is reached", () => {
    expect(quotaState({ period: "day", limit_minor: 0, exceeded: true, currency: "USD" }, "$0.00")).toEqual({
      badge: { label: "AI off", tone: "neutral" },
      line: "The AI is off for today: the limit is $0.00",
    });
    expect(quotaState({ period: "month", limit_minor: 0, exceeded: true, currency: "USD" }, "$0.00").line).toBe(
      "The AI is off for this month: the limit is $0.00",
    );
  });

  it("shows what is used of a limit, and badges one that is reached", () => {
    expect(quotaState({ period: "day", limit_minor: 500, exceeded: true, currency: "USD" }, "$5.10")).toEqual({
      badge: { label: "Limit reached", tone: "danger" },
      line: "$5.10 of $5.00",
    });
    expect(quotaState({ period: "day", limit_minor: 500, exceeded: false, currency: "USD" }, "$1.00").badge).toBeNull();
  });
});

describe("quotaNote and limitSetMessage", () => {
  const day = { period: "day" as const, limit_minor: 3000, currency: "USD", source: "organization" as const };
  const month = { period: "month" as const, limit_minor: 1100, currency: "USD", source: "plan" as const };

  it("flags a daily limit the plan's monthly limit makes unreachable", () => {
    expect(quotaNote(day, [day, month])).toBe(" (above your plan’s monthly limit of $11.00, which stops the AI first)");
    expect(quotaNote(month, [day, month])).toBe(" (your plan’s limit)");
    const own = { ...month, limit_minor: 5000, source: "organization" as const };
    expect(quotaNote(day, [day, own])).toBe("");
    expect(quotaNote({ ...day, source: "default" }, [day, own])).toBe(" (platform default)");
    // A monthly limit of 0 is the AI off, not a limit the day is above.
    expect(quotaNote(day, [day, { ...own, limit_minor: 0 }])).toBe("");
  });

  it("says the plan caps a monthly limit set above it, and how to go higher", () => {
    expect(limitSetMessage("month", 5000, month)).toBe(
      "Your plan allows at most $11.00 of AI spend a month, so the monthly limit is $11.00. To go higher, choose a bigger plan on Plan and usage.",
    );
    expect(limitSetMessage("month", 1000, { ...month, limit_minor: 1000, source: "organization" })).toBe("Monthly limit set to $10.00.");
    expect(limitSetMessage("day", 3000, day)).toBe("Daily limit set to $30.00.");
  });
});
