import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { ACTION_LABEL, affordable, affordLine, creditsText, creditsEnd, entryLine, grantLabel, leftShare, priceRows } from "@/lib/credits";

/** The actions a price list charges credits for: the keys under its `actions:` line. */
function pricedActions(yaml: string): string[] {
  const lines = yaml.split("\n");
  const start = lines.indexOf("actions:");
  const actions: string[] = [];
  for (const line of lines.slice(start + 1)) {
    const priced = /^ {2}([a-z0-9_]+): \d+\s*$/.exec(line);
    if (priced?.[1]) actions.push(priced[1]);
    else if (line.trim() && !line.startsWith("  ")) break;
  }
  return start < 0 ? [] : actions;
}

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

  it("has a plain name for everything a price list charges for", () => {
    const plans = join(__dirname, "../../api/src/mos/plans");
    const lists = readdirSync(plans).filter((f) => /^price_list\.v\d+\.yaml$/.test(f));
    expect(lists.length).toBeGreaterThanOrEqual(2);
    for (const file of lists) {
      const actions = pricedActions(readFileSync(join(plans, file), "utf8"));
      expect(actions, file).toContain("post");
      expect(actions.filter((a) => !(a in ACTION_LABEL)), file).toEqual([]);
    }
    const rows = priceRows({ image_best: 35, image_fast: 10, video_5s_kling: 150, image: 20 });
    expect(rows.map((r) => r.label)).toEqual(["A picture, Fast", "A picture", "A picture, Best", "5 seconds of video, Best"]);
    // No name reads like a key.
    expect(Object.values(ACTION_LABEL).filter((label) => /_|^[a-z]/.test(label))).toEqual([]);
  });

  it("shows how much is left, and nothing when there are no credits at all", () => {
    const grant = (credits: number, left: number) => ({ source: "plan" as const, credits, left, expires_at: null, refund: false });
    expect(leftShare([grant(2000, 1500), grant(1000, 0)])).toBe(50);
    expect(leftShare([])).toBeNull();
    expect(affordable(1980, 60)).toBe(33);
    expect(affordable(10, 0)).toBe(0);
  });

  it("counts pictures at the cheapest level the balance pays for", () => {
    const v2 = { post: 60, image_fast: 10, image: 20, image_best: 35 };
    expect(affordLine(10, v2)).toBe("Enough for about 0 posts or 1 Fast picture.");
    expect(affordLine(1980, v2)).toBe("Enough for about 33 posts or 198 Fast pictures.");
    // A price list without levels (v1) counts plain pictures.
    expect(affordLine(45, { post: 60, image: 20 })).toBe("Enough for about 0 posts or 2 pictures.");
    expect(affordLine(60, { post: 60 })).toBe("Enough for about 1 post or 0 pictures.");
  });

  it("names what took or added credits", () => {
    const at = "2026-12-20T07:00:00Z";
    expect(entryLine({ kind: "spend", action: "image", credits: 20, source: null, created_at: at, refund: false })).toEqual({
      label: "A picture",
      amount: "-20",
      added: false,
    });
    expect(entryLine({ kind: "grant", action: null, credits: 1000, source: "pack", created_at: at, refund: false })).toEqual({
      label: "Credit pack",
      amount: "+1,000",
      added: true,
    });
  });

  it("names a refund as a refund, never as credits added by support (tester-c #2)", () => {
    const at = "2026-12-20T07:00:00Z";
    const back = { kind: "grant" as const, action: "video_5s_kling", credits: 150, source: "adjustment", created_at: at, refund: true };
    expect(entryLine(back)).toEqual({ label: "Given back: 5 seconds of video, Best", amount: "+150", added: true });
    const grant = { source: "adjustment" as const, credits: 150, left: 150, expires_at: null, refund: false };
    expect(grantLabel({ ...grant, refund: true })).toBe("Given back for work that failed");
    expect(grantLabel(grant)).toBe("Added by support");
  });

  it("does not count refunded credits as used (tester-c #3)", () => {
    // 7,625 granted, 215 used net: a refund line left on its own adds nothing granted.
    const g = (credits: number, left: number, refund = false) => ({ source: "pack" as const, credits, left, expires_at: null, refund });
    expect(100 - (leftShare([g(25, 0), g(1100, 1100), g(6500, 6160), g(150, 150, true)]) ?? 0)).toBe(3);
  });

});

describe("when credits stop counting (t3-04)", () => {
  it("names the last day, or the day and time, on the business's clock", () => {
    // December's credits end at 00:00 UTC on 1 Jan: 05:30 on 1 Jan in India.
    expect(creditsEnd("2027-01-01T00:00:00+00:00", "Asia/Kolkata")).toBe("Use before 1 Jan 2027, 5:30 am (Kolkata time).");
    // An end at midnight there is "use by" the day before, the last day they still count.
    expect(creditsEnd("2027-01-01T00:00:00+00:00", "UTC")).toBe("Use by 31 Dec 2026.");
    expect(creditsEnd("2026-12-31T18:30:00+00:00", "Asia/Kolkata")).toBe("Use by 31 Dec 2026.");
    // West of UTC they end the evening before.
    expect(creditsEnd("2027-01-01T00:00:00+00:00", "America/New_York")).toBe("Use before 31 Dec 2026, 7:00 pm (New York time).");
  });
});
