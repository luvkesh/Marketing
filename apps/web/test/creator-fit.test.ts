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
    expect(fitLabel(100, onlyEngagement)).toBe("Fit 30 of 30 checked (70 of 100 points could not be checked)");
  });

  it("adds up to the parts shown, not the rescaled score", () => {
    const noCountry = {
      topics: { points: 50, of: 50, shared: ["beaches"] },
      engagement: { points: 15, of: 30, rate: "1.5" },
      country: { points: null, reason: "The platform reports no audience country." },
    };
    // The API's score is 81 (65 of 80, rescaled); the badge says what the parts add up to.
    expect(fitLabel(81, noCountry)).toBe("Fit 65 of 80 checked (20 of 100 points could not be checked)");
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
