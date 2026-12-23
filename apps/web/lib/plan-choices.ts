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

/**
 * The top card's button: "Upgrade plan" only when a plan of the list costs more than the one
 * the business is on. On a plan outside the list (the default unlimited one) every choice may
 * be smaller, so it says "Change plan"; someone who may not ask sees "See plans".
 */
export function headerButton(plans: readonly PlanChoice[], canAsk: boolean): string {
  if (!canAsk) return "See plans";
  const now = plans.find((p) => p.current);
  return now && plans.some((p) => p.price_month_minor > now.price_month_minor) ? "Upgrade plan" : "Change plan";
}

type Usage = { limit: string; used: number };

/**
 * What the business already uses beyond a plan's limits, in words, so a smaller plan is not
 * asked for blind. Nothing is removed on a smaller plan; new ones wait until it is back under.
 */
export function overLimits(plan: PlanChoice, usage: readonly Usage[]): string[] {
  const used = (limit: string) => usage.find((u) => u.limit === limit)?.used ?? 0;
  const lines: string[] = [];
  const brands = used("brands");
  if (brands > plan.brands) {
    lines.push(`You have ${brands} brands; ${plan.name} allows ${plan.brands}. New brands would wait until you are under it.`);
  }
  const seats = used("seats");
  if (seats > plan.seats) {
    lines.push(
      `You have ${seats} people (with open invitations); ${plan.name} allows ${plan.seats}. New invitations would wait until you are under it.`,
    );
  }
  const posts = used("posts_month");
  if (posts > plan.posts_month) {
    lines.push(`You sent ${posts} posts this month; ${plan.name} allows ${plan.posts_month} a month.`);
  }
  return lines;
}

/** "You asked for Growth (monthly) on 22 Dec 2026"; a plan with no monthly fee has no billing. */
export function requestTitle(
  request: { plan: string; billing: "monthly" | "yearly" },
  asked: PlanChoice | undefined,
  on: string,
): string {
  const name = asked?.name ?? request.plan;
  const billing = asked && asked.price_month_minor === 0 ? "" : ` (${BILLING_LABEL[request.billing].toLowerCase()})`;
  return `You asked for ${name}${billing} on ${on}`;
}

/**
 * The last request, when the AutoGrow X team declined it: "Your request for Growth was
 * declined on 22 Dec 2026", and the body with their reason.
 */
export function declinedNotice(
  declined: { plan: string; reason: string },
  asked: PlanChoice | undefined,
  on: string,
  canAsk: boolean,
): { title: string; body: string } {
  const reason = declined.reason.trim();
  const why = reason ? `Why: ${/[.!?]$/.test(reason) ? reason : `${reason}.`} ` : "";
  return {
    title: `Your request for ${asked?.name ?? declined.plan} was declined on ${on}`,
    body: `${why}Your plan stays as it is.${canAsk ? " You can pick a plan below to ask again." : ""}`,
  };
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
