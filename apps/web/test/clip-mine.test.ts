import { describe, expect, it } from "vitest";

import { clock, creditsFor, placeOf, runSteps, seconds, size } from "@/lib/clip-mine";

describe("Clip Mine helpers", () => {
  it("shows times as a clock", () => {
    expect(clock(0)).toBe("0:00");
    expect(clock(754_000)).toBe("12:34");
    expect(clock(3_723_000)).toBe("1:02:03");
    expect(seconds({ start_ms: 12_000, end_ms: 44_400 })).toBe("32 s");
  });

  it("places a clip on the bar of the whole video", () => {
    expect(placeOf({ start_ms: 60_000, end_ms: 90_000 }, 600_000)).toEqual({ at: 0.1, w: 0.05 });
    // Never past the end, and nothing without a length.
    expect(placeOf({ start_ms: 590_000, end_ms: 650_000 }, 600_000)?.w).toBeCloseTo(1 - 590 / 600, 4);
    expect(placeOf({ start_ms: 0, end_ms: 10 }, null)).toBeNull();
  });

  it("follows a run step by step and stops where it failed", () => {
    expect(runSteps("listening").map((s) => s.state)).toEqual(["done", "now", "todo", "todo", "todo"]);
    expect(runSteps("ready").every((s) => s.state === "done")).toBe(true);
    expect(runSteps("failed").map((s) => s.state)).toEqual(["stopped", "todo", "todo", "todo", "todo"]);
    expect(runSteps("failed", 3).map((s) => s.state)).toEqual(["done", "done", "done", "stopped", "todo"]);
  });

  it("adds up the most credits a video can take", () => {
    const prices = { credits_per_minute: 5, credits_per_clip: 25 };
    expect(creditsFor(42, 10, prices)).toBe(42 * 5 + 10 * 25);
    expect(creditsFor(0.2, 1, prices)).toBe(5 + 25);
  });

  it("says file sizes in plain units", () => {
    expect(size(2 * 1024 ** 3)).toBe("2 GB");
    expect(size(25 * 1024 ** 2)).toBe("25 MB");
  });
});
