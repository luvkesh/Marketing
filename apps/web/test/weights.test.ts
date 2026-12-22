import { describe, expect, it } from "vitest";

import { shareShown } from "@/components/weight-allocator";
import { previewPercentages } from "@/lib/weights";

describe("previewPercentages", () => {
  it("matches the reference mock (280% raw)", () => {
    const shown = previewPercentages({ a: 5, b: 5, c: 100, d: 100, e: 70 });
    expect(shown).toEqual({ a: 1.8, b: 1.8, c: 35.7, d: 35.7, e: 25 });
  });

  it("always totals exactly 100.0 and keeps zero at zero", () => {
    for (let i = 0; i < 500; i++) {
      const raw: Record<string, number> = {};
      const n = 1 + (i % 9);
      for (let j = 0; j < n; j++) raw[`k${j}`] = (i * 37 + j * 53) % 101;
      if (Object.values(raw).every((v) => v === 0)) raw.k0 = 1;
      const shown = previewPercentages(raw)!;
      const tenths = Object.values(shown).reduce((s, v) => s + Math.round(v * 10), 0);
      expect(tenths).toBe(1000);
      for (const [k, v] of Object.entries(raw)) if (v === 0) expect(shown[k]).toBe(0);
    }
  });

  it("returns null when nothing has weight", () => {
    expect(previewPercentages({ a: 0, b: 0 })).toBeNull();
    expect(previewPercentages({})).toBeNull();
  });
});

describe("shareShown (bug sweep T1-15)", () => {
  it("shows equal values with the same share", () => {
    const total = 50 * 4 + 80;
    expect(new Set([50, 50, 50, 50].map((v) => shareShown(v, total)))).toEqual(new Set(["17.9"]));
    expect(shareShown(80, total)).toBe("28.6");
  });
});
