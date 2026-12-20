import type { Schemas } from "@mos/api-client";

type Missing = Schemas["MissingFeatureOut"];

/** The menu pages that belong to a plan feature (mos.plans.features on the API). */
export const SEGMENT_FEATURE: Record<string, string> = {
  email: "campaigns",
  whatsapp: "campaigns",
  ads: "ads",
  competitors: "insights",
  reviews: "insights",
  reports: "team_tools",
  export: "team_tools",
  schedules: "autopilot",
};

/** Pages whose menu name covers more than the plan feature say what is held back themselves. */
export const NOTICE: Record<string, { title: string; body: string }> = {
  export: {
    title: "Data export",
    body: "Exports you made earlier stay here to download, and deleting works on every plan. A new export starts once you move up.",
  },
};

export interface PlanNeed {
  /** The lowest plan that includes the page's feature, for the menu badge. */
  plan: string;
  /** Every plan that includes it, in words: "Growth and Scale". */
  plans: string;
}

function inWords(names: readonly string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** By menu segment, the plan a page needs when the organization's plan leaves it out. */
export function planNeeds(missing: readonly Missing[]): Record<string, PlanNeed> {
  const byFeature = new Map(missing.map((m) => [m.feature, m.included_in]));
  const out: Record<string, PlanNeed> = {};
  for (const [segment, feature] of Object.entries(SEGMENT_FEATURE)) {
    const plans = byFeature.get(feature);
    const first = plans?.[0];
    if (plans && first) out[segment] = { plan: first, plans: inWords(plans) };
  }
  return out;
}
