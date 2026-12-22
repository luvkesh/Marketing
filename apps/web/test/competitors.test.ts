import { describe, expect, it } from "vitest";

import { watchHint } from "@/lib/competitors";

describe("watching a competitor's page", () => {
  it("names only the chosen competitor's sites (R1-08)", () => {
    expect(watchHint(["goibibo.com"])).toBe("A page on goibibo.com.");
    expect(watchHint(["a.com", "b.com", "a.com"])).toBe("A page on a.com, b.com.");
    expect(watchHint(["a.com", "b.com", "c.com", "d.com"])).toBe("A page on a.com, b.com, c.com or another of their 4 sites.");
    expect(watchHint([])).toBeNull();
  });
});
