import { describe, expect, it } from "vitest";

import { approvableHere, changeWords, leadHeadline, longDate, realmOf, shortDate } from "@/lib/daily";

const mv = (value: string | null, reason?: string) => ({
  status: value === null ? "unavailable" : "ok",
  value,
  unit: "percent",
  currency: null,
  classification: "calculated",
  reason: reason ?? null,
});

describe("The Daily Grow", () => {
  it("says a change in words, good or bad by what the number is for", () => {
    expect(changeWords(mv("12.5"))).toEqual({ text: "Up 12.5% on the day before", tone: "up" });
    expect(changeWords(mv("-40.0"))).toEqual({ text: "Down 40% on the day before", tone: "down" });
    // Spend going up is not good news.
    expect(changeWords(mv("10.0"), false).tone).toBe("down");
    expect(changeWords(mv("0.0")).text).toBe("Same as the day before");
  });

  it("never shows a missing change as zero", () => {
    expect(changeWords(mv(null, "a day has no value")).tone).toBe("none");
    expect(changeWords(mv(null, "the day before was zero")).text).toContain("None the day before");
  });

  it("leads with the first thing to do, else what waits, else a quiet morning", () => {
    expect(leadHeadline([{ title: "Decide the 2 waiting approvals" }], 2)).toBe("Decide the 2 waiting approvals");
    expect(leadHeadline([], 1)).toBe("1 thing waits for you");
    expect(leadHeadline([], 0)).toBe("A quiet morning");
    expect(leadHeadline([], null)).toBe("A quiet morning");
  });

  it("offers Approve only for low-risk requests that are not one's own", () => {
    expect(approvableHere({ low_risk: true, status: "pending" }, false)).toBe(true);
    expect(approvableHere({ low_risk: true, status: "pending" }, true)).toBe(false);
    expect(approvableHere({ low_risk: false, status: "pending" }, false)).toBe(false);
  });

  it("writes the brand's dates as a paper does, and picks the sample numbers only when asked", () => {
    expect(longDate("2026-12-28")).toMatch(/^Monday,? 28 December 2026$/);
    expect(shortDate("2026-12-27")).toContain("27 December");
    expect(realmOf("1")).toBe("demo");
    expect(realmOf(undefined)).toBe("live");
  });
});
