import { describe, expect, it } from "vitest";

import { barsOf, hueOf, liftAt, liftShort, shortCount } from "@/lib/radar";
import { sparkPaths } from "@/lib/spark-line";

describe("Spark Radar's tiles and bars", () => {
  it("leaves out a video with no view count rather than drawing a bar of 0", () => {
    const { bars, usual } = barsOf(
      [
        { id: "c", views: 600, standout: true, posted_at: "2026-12-03" },
        { id: "b", views: null, standout: false, posted_at: "2026-12-02" },
        { id: "a", views: 100, standout: false, posted_at: "2026-12-01" },
      ],
      120,
    );
    expect(bars.map((b) => b.id)).toEqual(["a", "c"]); // oldest first
    expect(bars[1]!.h).toBe("100.0%");
    expect(usual).toBe("20.0%");
  });

  it("has no usual line when the usual is not known", () => {
    expect(barsOf([{ id: "a", views: 5, standout: false, posted_at: "x" }], null).usual).toBeNull();
  });

  it("writes lifts and counts short", () => {
    expect(liftShort("6.54")).toBe("6.5×");
    expect(liftShort("12.4")).toBe("12×");
    expect(liftShort(null)).toBeNull();
    expect(liftAt("20")).toBe(1);
    expect(liftAt(null)).toBe(0);
    expect(shortCount(64736)).toBe("64.7K");
    expect(hueOf("same")).toBe(hueOf("same"));
    expect(hueOf("same")).toBeGreaterThanOrEqual(0);
    expect(hueOf("same")).toBeLessThan(6);
  });
});

describe("the trend line", () => {
  it("breaks where a day has no number, never drawing it as zero", () => {
    const p = sparkPaths([1, 2, null, 4, 5]);
    expect(p.known).toBe(4);
    expect(p.line.match(/M/g)).toHaveLength(2);
    expect(p.last?.x).toBe(100);
  });

  it("draws nothing without numbers", () => {
    expect(sparkPaths([null, null])).toEqual({ line: "", fill: "", last: null, known: 0 });
  });
});
