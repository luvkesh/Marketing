import { describe, expect, it } from "vitest";

import { limitClash } from "@/lib/cost-limits";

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
