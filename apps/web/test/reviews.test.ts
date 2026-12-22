import { describe, expect, it } from "vitest";

import { channelLabel, flagLabel, maxReply, reviewStatus, shownFlags, stars } from "@/lib/reviews";

describe("reviews", () => {
  it("shows ratings as five stars", () => {
    expect(stars(4)).toBe("★★★★☆");
    expect(stars(1)).toBe("★☆☆☆☆");
    expect(stars(9)).toBe("★★★★★");
  });

  it("names channels, statuses and flags in plain words", () => {
    expect(channelLabel("google_play")).toBe("Google Play");
    expect(channelLabel("other")).toBe("other");
    expect(reviewStatus("dismissed").label).toBe("Set aside");
    expect(flagLabel("urgent").label).toBe("Needs a person");
  });

  it("limits replies only where the platform does", () => {
    expect(maxReply("google_play")).toBe(350);
    expect(maxReply("app_store")).toBeUndefined();
  });

  it("drops the waiting badge from a review set aside", () => {
    expect(shownFlags(["complaint", "needs_reply"], "dismissed")).toEqual(["complaint"]);
    expect(shownFlags(["complaint", "needs_reply"], "new")).toEqual(["complaint", "needs_reply"]);
  });
});
