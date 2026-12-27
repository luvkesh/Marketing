import { describe, expect, it } from "vitest";

import { STAGE, count, isStale, stageOf, trendKind } from "@/lib/trend-pages";

describe("trend pages", () => {
  it("names every stage in plain words", () => {
    expect(stageOf("live")).toEqual({
      label: "Live, verified",
      tone: "success",
    });
    expect(stageOf("over_quota").label).toBe("Waiting: daily limit reached");
    expect(stageOf("something_new").label).toBe("something new");
    for (const { label } of Object.values(STAGE))
      expect(label).not.toMatch(/_/);
  });

  it("keeps not listed apart from zero", () => {
    expect(count(null)).toBe("not listed");
    expect(count(0)).toBe("0");
    expect(count(1200)).toBe("1,200");
  });
});

describe("an old trend (bug t2-5)", () => {
  it("is stale two weeks after its window ended", () => {
    expect(isStale("2026-10-14", "2026-12-24")).toBe(true);
    expect(isStale("2026-12-20", "2026-12-24")).toBe(false);
    expect(isStale("2026-12-10", "2026-12-24")).toBe(false);
    expect(isStale("2026-12-09", "2026-12-24")).toBe(true);
  });
  it("is not called new this week", () => {
    expect(trendKind("emerging", "8 Oct 2026 to 14 Oct 2026", true)).toBe("New in 8 Oct 2026 to 14 Oct 2026");
    expect(trendKind("emerging", "x", false)).toBe("New this week");
    expect(trendKind("rising", "x", true)).toBe("Rising");
  });
});
