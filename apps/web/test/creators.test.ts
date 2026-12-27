import { describe, expect, it } from "vitest";

import { CREATOR_FILTERS, creatorStatus, fitParts, followersText } from "@/lib/creators";

describe("creators", () => {
  it("never shows a missing count as zero", () => {
    expect(followersText(null)).toBe("Followers not shared by the platform");
    expect(followersText(12400)).toBe("12,400 followers");
  });

  it("explains the fit part by part", () => {
    expect(
      fitParts({
        rule: "creator-fit@1",
        topics: { points: 25, of: 50, shared: ["travel"] },
        engagement: { points: null, reason: "The platform returned no follower or post counts." },
        country: { points: 20, of: 20, country: "IN" },
      }),
    ).toEqual([
      "Topics in common: 25 of 50 (travel)",
      "Engagement: left out (The platform returned no follower or post counts.)",
      "Followers in your markets: 20 of 20 (IN)",
    ]);
    expect(creatorStatus("dismissed").label).toBe("Not a fit");
  });
});

describe("creator filters", () => {
  it("lists creators marked not a fit on their own tab", () => {
    expect(CREATOR_FILTERS.find((f) => f.value === "dismissed")?.label).toBe("Not a fit");
  });
});
