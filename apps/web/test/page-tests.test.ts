import { describe, expect, it } from "vitest";

import { conclusionText, points, slugFrom, testStatus } from "@/lib/page-tests";

describe("page tests", () => {
  it("names statuses and results in plain words", () => {
    expect(testStatus("draft").label).toBe("Getting ready");
    expect(conclusionText("inconclusive")).toBe("Too early to say.");
    expect(conclusionText("other")).toBe("other");
  });

  it("makes a slug for the new page", () => {
    expect(slugFrom("B", "about")).toBe("about-b");
    expect(slugFrom("New headline!", "/offers")).toBe("offers-new-headline");
  });

  it("shows differences in points with a sign", () => {
    expect(points(1.234)).toBe("+1.23 points");
    expect(points(-0.5)).toBe("-0.5 points");
    expect(points(null)).toBeNull();
  });
});
