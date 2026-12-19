import { describe, expect, it } from "vitest";

import { type BestTime, bestTimeFor, channelOf, evidence, hourLabel } from "@/lib/best-time";

describe("best time to post", () => {
  it("says an hour in plain words", () => {
    expect([0, 9, 12, 18, 23].map(hourLabel)).toEqual(["12 am", "9 am", "12 pm", "6 pm", "11 pm"]);
  });

  it("finds the chosen channel's suggestion, and none for other channels", () => {
    const times = [{ channel: "instagram", posts: 14, hour_posts: 4 }] as BestTime[];
    expect(channelOf("instagram/reel")).toBe("instagram");
    expect(channelOf("")).toBe("");
    expect(bestTimeFor(times, "instagram")).toBe(times[0]);
    expect(bestTimeFor(times, "email")).toBeUndefined();
    expect(evidence(times[0]!)).toBe("From 14 of your own posts in the last 180 days, 4 of them sent around this time.");
  });
});
