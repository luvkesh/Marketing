import { describe, expect, it } from "vitest";

import { limitClash, quotaState } from "@/lib/cost-limits";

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
