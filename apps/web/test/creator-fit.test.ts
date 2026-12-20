import { describe, expect, it } from "vitest";

import { placeName } from "@/lib/ads";
import { fitLabel } from "@/lib/creator-fit";

describe("fitLabel", () => {
  it("says when only some of the fit could be checked", () => {
    const onlyEngagement = {
      topics: { points: null, reason: "No topics given to compare." },
      engagement: { points: 30, of: 30, rate: "4.2" },
      country: { points: null, reason: "The brand has no markets listed under Products." },
    };
    expect(fitLabel(100, onlyEngagement)).toBe("Fit 100 of 100 (only 30 of 100 points could be checked)");
  });

  it("is a plain score when every part was compared", () => {
    const all = {
      topics: { points: 25, of: 50 },
      engagement: { points: 30, of: 30 },
      country: { points: 20, of: 20 },
    };
    expect(fitLabel(75, all)).toBe("Fit 75 of 100");
  });
});

describe("placeName", () => {
  it("names a country from its code", () => {
    expect(placeName("IN")).toBe("India");
    expect(placeName("GB")).toBe("United Kingdom");
  });
});
