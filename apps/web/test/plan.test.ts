import { describe, expect, it } from "vitest";

import { aiCurrencyNote, unmeteredText, usageText, usedShare } from "@/lib/plan";

const limit = (l: "seats" | "ai_spend_month_minor", used: number, allowed: number | null) => ({
  limit: l,
  used,
  allowed,
  reached: allowed !== null && used >= allowed,
});

describe("plan usage", () => {
  it("writes counts and money out, with no limit said in words", () => {
    expect(usageText(limit("seats", 3, 5), "USD")).toBe("3 of 5");
    expect(usageText(limit("seats", 3, null), "USD")).toBe("3 (no limit)");
    expect(usageText(limit("ai_spend_month_minor", 420, 1000), "USD")).toMatch(/4\.20.*10\.00/);
  });

  it("caps the meter at 100 and has none without a limit", () => {
    expect(usedShare(limit("seats", 1, 4))).toBe(25);
    expect(usedShare(limit("seats", 9, 4))).toBe(100);
    expect(usedShare(limit("seats", 0, 0))).toBe(100);
    expect(usedShare(limit("seats", 2, null))).toBeNull();
  });
});

describe("plan words", () => {
  it("says AI spend is counted in US dollars, not converted", () => {
    expect(aiCurrencyNote("USD")).toBe(
      "Counted in US dollars, the currency the AI providers charge in, and not converted to yours.",
    );
    expect(aiCurrencyNote("JPY")).toMatch(/^Counted in JPY,/);
  });

  it("explains a plan without credits, and that the standard plan is not a trial", () => {
    expect(unmeteredText(false)).toBe("Your plan is not counted in credits, so there is no credits balance to watch.");
    expect(unmeteredText(true)).toMatch(/not a trial: it has no end date/);
  });
});
