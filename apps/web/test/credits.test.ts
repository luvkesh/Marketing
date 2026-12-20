import { describe, expect, it } from "vitest";

import { affordable, creditsText, entryLine, leftShare, priceRows } from "@/lib/credits";

describe("credits on Plan and usage", () => {
  it("writes credits in words, in the Indian number style", () => {
    expect(creditsText(1)).toBe("1 credit");
    expect(creditsText(123456)).toBe("1,23,456 credits");
  });

  it("lists prices in a fixed order and keeps actions it does not know", () => {
    const rows = priceRows({ video_5s_540p: 700, new_thing: 5, post: 60, image: 20 });
    expect(rows.map((r) => r.action)).toEqual(["post", "image", "video_5s_540p", "new_thing"]);
    expect(rows[0]).toEqual({ action: "post", label: "A finished post", credits: 60 });
    expect(rows[3]?.label).toBe("new_thing");
  });

  it("shows how much is left, and nothing when there are no credits at all", () => {
    const grant = (credits: number, left: number) => ({ source: "plan" as const, credits, left, expires_at: null });
    expect(leftShare([grant(2000, 1500), grant(1000, 0)])).toBe(50);
    expect(leftShare([])).toBeNull();
    expect(affordable(1980, 60)).toBe(33);
    expect(affordable(10, 0)).toBe(0);
  });

  it("names what took or added credits", () => {
    const at = "2026-12-20T07:00:00Z";
    expect(entryLine({ kind: "spend", action: "image", credits: 20, source: null, created_at: at })).toEqual({
      label: "A picture",
      amount: "-20",
      added: false,
    });
    expect(entryLine({ kind: "grant", action: null, credits: 1000, source: "pack", created_at: at })).toEqual({
      label: "Credit pack",
      amount: "+1,000",
      added: true,
    });
  });
});
