import { describe, expect, it } from "vitest";

import { ART } from "@/lib/art";
import { type PlanChoice, catalogueKeyFor, lineArt, planButton, planLimits, planStory } from "@/lib/plan-choices";
import { SITE_PLANS } from "@/lib/site-pricing";

const plan = (key: string, name: string, price: number, current = false): PlanChoice => ({
  key,
  name,
  price_month_minor: price,
  price_month_with_gst_minor: price,
  price_year_minor: price * 10,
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
});
