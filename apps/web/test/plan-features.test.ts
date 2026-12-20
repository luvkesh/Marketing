import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { planNeeds, SEGMENT_FEATURE } from "@/lib/plan-features";

describe("pages that need a higher plan", () => {
  it("names the lowest plan for the badge and every plan in words", () => {
    const needs = planNeeds([
      { feature: "campaigns", name: "email and WhatsApp campaigns", included_in: ["Growth", "Scale"] },
      { feature: "team_tools", name: "custom roles, saved reports and data export", included_in: ["Scale"] },
    ]);
    expect(needs).toEqual({
      email: { plan: "Growth", plans: "Growth and Scale" },
      whatsapp: { plan: "Growth", plans: "Growth and Scale" },
      reports: { plan: "Scale", plans: "Scale" },
      export: { plan: "Scale", plans: "Scale" },
    });
  });

  it("marks nothing when the plan leaves nothing out", () => {
    expect(planNeeds([])).toEqual({});
  });

  it("only maps pages that are in the menu", () => {
    const segments = new Set(NAV.map((item) => item.segment));
    expect(Object.keys(SEGMENT_FEATURE).filter((s) => !segments.has(s))).toEqual([]);
  });
});
