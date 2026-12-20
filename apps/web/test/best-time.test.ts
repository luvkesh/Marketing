import { describe, expect, it } from "vitest";

import { type BestTime, bestTimeFor, channelOf, chartSummary, dayBars, hourLabel, progress } from "@/lib/best-time";

const rate = (value: string | null) => ({ status: value === null ? "unavailable" : "ok", value }) as BestTime["hour_rate"];
const time = {
  channel: "instagram",
  hour: 18,
  posts: 9,
  needed: 12,
  hours: [
    { hour: 9, posts: 3, rate: rate("2.00") },
    { hour: 18, posts: 4, rate: rate("4.00") },
    { hour: 21, posts: 2, rate: rate(null) },
  ],
} as BestTime;

describe("best time to post", () => {
  it("says an hour in plain words", () => {
    expect([0, 9, 12, 18, 23].map(hourLabel)).toEqual(["12 am", "9 am", "12 pm", "6 pm", "11 pm"]);
  });

  it("finds the chosen channel's suggestion, and none for other channels", () => {
    expect(channelOf("instagram/reel")).toBe("instagram");
    expect(channelOf("")).toBe("");
    expect(bestTimeFor([time], "instagram")).toBe(time);
    expect(bestTimeFor([time], "email")).toBeUndefined();
  });

  it("draws the day as 24 bars: gaps for no posts, a stub for too few, the best hour marked", () => {
    const bars = dayBars(time);
    expect(bars).toHaveLength(24);
    expect(bars.filter((b) => b.kind === "none")).toHaveLength(21);
    expect(bars[0]).toMatchObject({ kind: "none", height: 0, label: "12 am: no posts" });
    expect(bars[9]).toMatchObject({ kind: "counted", height: 50, label: "9 am: 3 posts, 2.00% engagement" });
    expect(bars[18]).toMatchObject({ kind: "best", height: 100 });
    expect(bars[21]).toMatchObject({ kind: "thin", label: "9 pm: 2 posts, too few to judge" });
    expect(chartSummary(time)).toBe(
      "Your posts through the day. 9 am: 3 posts, 2.00% engagement. 6 pm: 4 posts, 4.00% engagement. 9 pm: 2 posts, too few to judge.",
    );
    expect(chartSummary({ ...time, hours: [] })).toBe("No posts with results yet.");
  });

  it("says how far a business is from a first suggestion", () => {
    expect(progress(time)).toBe(75);
    expect(progress({ ...time, posts: 40 })).toBe(100);
    expect(progress({ ...time, posts: 0 })).toBe(0);
  });
});
