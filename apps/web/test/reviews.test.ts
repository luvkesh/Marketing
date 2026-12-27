import { describe, expect, it } from "vitest";

import { channelLabel, flagLabel, maxReply, reviewStatus, reviewsHref, shownFlags, stars } from "@/lib/reviews";

describe("reviews", () => {
  it("links to older reviews after the last one shown, keeping the filter", () => {
    expect(reviewsHref("/o/a/b/c", "")).toBe("/o/a/b/c/reviews");
    expect(reviewsHref("/o/a/b/c", "complaint")).toBe("/o/a/b/c/reviews?flag=complaint");
    expect(reviewsHref("/o/a/b/c", "needs_reply", { reviewed_at: "2026-09-16T09:15:00+00:00", id: "r1" })).toBe(
      "/o/a/b/c/reviews?flag=needs_reply&before_at=2026-09-16T09%3A15%3A00%2B00%3A00&before_id=r1",
    );
  });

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
