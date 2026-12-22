/**
 * Plan & usage's "Change your plan" cards: what each price-list plan is called on its button
 * and what it adds, in the landing page's own words (lib/site-pricing.ts). Prices and limits
 * come from the API (`GET /plan/choices`), never from here.
 */
import type { Schemas } from "@mos/api-client";

import { ART, type ArtName } from "@/lib/art";
import { SITE_PLANS, type SiteLine } from "@/lib/site-pricing";

export type PlanChoice = Schemas["PlanChoiceOut"];

const PAYG: { icon: ArtName; line: string; adds: readonly SiteLine[] } = {
  icon: "wallet",
  line: "Buy credits and ask for work when you need it.",
  adds: [
    { icon: "coins", text: "Credit packs that last 12 months" },
    { icon: "notebook-pen", text: "Plans, posts, pictures and your calendar" },
  ],
};

const isArt = (name: string): name is ArtName => (ART as readonly string[]).includes(name);

/** A line's picture from the app's own icon set (a sparkle for one it does not have). */
export const lineArt = (name: string): ArtName => (isArt(name) ? name : "sparkles");

/** The plan's picture, one line about it and what it adds (from the landing page's list). */
export function planStory(key: string): {
  icon: ArtName;
  line: string;
  adds: readonly SiteLine[];
  popular: boolean;
} {
  if (key === "payg") return { ...PAYG, popular: false };
  const site = SITE_PLANS.find((p) => p.key === key);
  return {
    icon: lineArt(site?.icon ?? ""),
    line: site?.line ?? "",
    adds: site?.adds ?? [],
    popular: site?.popular === true,
  };
}

/**
 * The button on a plan's card: "Upgrade" to a plan that costs more than the current one,
 * "Move" to one that costs less, "Choose" while the business is on a plan outside the price
 * list (the default unlimited one, or one made for it).
 */
export function planButton(plan: PlanChoice, plans: readonly PlanChoice[]): string {
  const now = plans.find((p) => p.current);
  if (!now) return `Choose ${plan.name}`;
  return plan.price_month_minor > now.price_month_minor ? `Upgrade to ${plan.name}` : `Move to ${plan.name}`;
}

/** "3 brands, 5 people, 100 posts a month". */
export function planLimits(plan: PlanChoice): string {
  const brands = `${plan.brands} ${plan.brands === 1 ? "brand" : "brands"}`;
  const people = `${plan.seats} ${plan.seats === 1 ? "person" : "people"}`;
  return `${brands}, ${people}, up to ${plan.posts_month} posts a month`;
}

export const BILLING_LABEL: Record<"monthly" | "yearly", string> = {
  monthly: "Monthly",
  yearly: "Yearly",
};

/**
 * The catalogue plan the back office should pick for a business's request: the newest price
 * list's (`growth_v2`), or else the newest version of that plan in the catalogue
 * (`growth_v1`), or null when the catalogue has none (`mos.cli plans-sync` not run yet).
 */
export function catalogueKeyFor(
  asked: { plan: string; catalogue_key: string },
  plans: readonly { key: string }[],
): string | null {
  if (plans.some((p) => p.key === asked.catalogue_key)) return asked.catalogue_key;
  const version = (key: string) => Number(key.slice(asked.plan.length + 2));
  const older = plans
    .map((p) => p.key)
    .filter((k) => k.startsWith(`${asked.plan}_v`) && Number.isInteger(version(k)))
    .sort((a, b) => version(b) - version(a));
  return older[0] ?? null;
}
