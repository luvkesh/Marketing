import { describe, expect, it } from "vitest";

import { ART } from "@/lib/art";
import {
  type PlanChoice,
  catalogueKeyFor,
  headerButton,
  lineArt,
  overLimits,
  planButton,
  planLimits,
  planStory,
  requestTitle,
  declinedNotice,
} from "@/lib/plan-choices";
import { SITE_PLANS } from "@/lib/site-pricing";

const plan = (key: string, name: string, price: number, current = false): PlanChoice => ({
  key,
  name,
  price_month_minor: price,
  price_month_with_gst_minor: price,
  price_year_minor: price * 10,
  price_year_with_gst_minor: price * 10,
  credits_month: 1000,
  seats: 5,
  brands: 3,
  posts_month: 100,
  autopilot: true,
  features: [],
  current,
});

describe("plan choices on Plan & usage", () => {
  it("says Choose while the business is on a plan outside the price list", () => {
    const plans = [plan("starter", "Starter", 199900), plan("growth", "Growth", 599900)];
    expect(planButton(plans[1]!, plans)).toBe("Choose Growth");
  });

  it("says Upgrade to a dearer plan and Move to a cheaper one", () => {
    const plans = [
      plan("starter", "Starter", 199900),
      plan("growth", "Growth", 599900, true),
      plan("scale", "Scale", 1499900),
    ];
    expect(planButton(plans[2]!, plans)).toBe("Upgrade to Scale");
    expect(planButton(plans[0]!, plans)).toBe("Move to Starter");
  });

  it("names the limits in plain words", () => {
    expect(planLimits({ ...plan("payg", "Pay as you go", 0), brands: 1, seats: 1, posts_month: 15 })).toBe(
      "1 brand, 1 person, up to 15 posts a month",
    );
  });

  it("uses only pictures the app has, for every plan and line", () => {
    for (const key of ["payg", ...SITE_PLANS.map((p) => p.key)]) {
      const story = planStory(key);
      expect(ART).toContain(story.icon);
      for (const line of story.adds) expect(ART).toContain(lineArt(line.icon));
    }
    expect(planStory("growth").popular).toBe(true);
  });

  it("picks the newest catalogue version of the plan asked for", () => {
    const asked = { plan: "growth", catalogue_key: "growth_v2" };
    expect(catalogueKeyFor(asked, [{ key: "growth_v2" }, { key: "growth_v1" }])).toBe("growth_v2");
    expect(catalogueKeyFor(asked, [{ key: "growth_v1" }, { key: "scale_v1" }])).toBe("growth_v1");
    expect(catalogueKeyFor(asked, [{ key: "unlimited" }])).toBeNull();
  });

  it("says Upgrade plan only when a dearer plan exists, else Change plan", () => {
    const list = [plan("starter", "Starter", 199900), plan("growth", "Growth", 599900)];
    // On the default unlimited plan (none of the list is current) every choice may be smaller.
    expect(headerButton(list, true)).toBe("Change plan");
    expect(headerButton([list[0]!, { ...list[1]!, current: true }], true)).toBe("Change plan");
    expect(headerButton([{ ...list[0]!, current: true }, list[1]!], true)).toBe("Upgrade plan");
    expect(headerButton(list, false)).toBe("See plans");
  });

  it("warns when the business already uses more than a plan allows", () => {
    const starter = { ...plan("starter", "Starter", 199900), brands: 1, seats: 2, posts_month: 30 };
    const usage = [
      { limit: "brands", used: 2 },
      { limit: "seats", used: 2 },
      { limit: "posts_month", used: 3 },
    ];
    expect(overLimits(starter, usage)).toEqual([
      "You have 2 brands; Starter allows 1. New brands would wait until you are under it.",
    ]);
    expect(overLimits({ ...starter, brands: 5 }, usage)).toEqual([]);
  });

  it("names no billing for a plan without a monthly fee", () => {
    const payg = plan("payg", "Pay as you go", 0);
    expect(requestTitle({ plan: "payg", billing: "monthly" }, payg, "22 Dec 2026")).toBe(
      "You asked for Pay as you go on 22 Dec 2026",
    );
    expect(requestTitle({ plan: "growth", billing: "yearly" }, plan("growth", "Growth", 599900), "22 Dec 2026")).toBe(
      "You asked for Growth (yearly) on 22 Dec 2026",
    );
  });

  it("tells the business its last request was declined, and why", () => {
    const growth = plan("growth", "Growth", 599900);
    expect(declinedNotice({ plan: "growth", reason: "Talked, staying put" }, growth, "22 Dec 2026", true)).toEqual({
      title: "Your request for Growth was declined on 22 Dec 2026",
      body: "Why: Talked, staying put. Your plan stays as it is. You can pick a plan below to ask again.",
    });
    expect(declinedNotice({ plan: "growth", reason: "" }, undefined, "22 Dec 2026", false).body).toBe("Your plan stays as it is.");
  });
});
