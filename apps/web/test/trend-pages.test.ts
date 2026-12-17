import { describe, expect, it } from "vitest";

import { STAGE, count, stageOf } from "@/lib/trend-pages";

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
