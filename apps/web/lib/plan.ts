import type { Schemas } from "@mos/api-client";

import { formatMinor } from "@/lib/money";
import { count } from "@/lib/numbers";

type Limit = Schemas["LimitOut"];

export const LIMIT_LABEL: Record<Limit["limit"], string> = {
  seats: "People",
  brands: "Brands",
  ai_spend_month_minor: "AI spend this month",
  posts_month: "Posts this month",
};

export const LIMIT_HINT: Record<Limit["limit"], string> = {
  seats: "Members and open invitations.",
  brands: "Brands in use (archived ones do not count).",
  ai_spend_month_minor: "What the AI cost this month, all brands (UTC month).",
  posts_month: "Posts going out through a connected account this month (UTC month).",
};

/** Beside AI spend: the currency it is counted in, as it is not converted to the business's. */
export function aiCurrencyNote(aiCurrency: string): string {
  return `Counted in ${currencyName(aiCurrency)}, the currency the AI providers charge in, and not converted to yours.`;
}

const CURRENCY_NAME: Record<string, string> = { USD: "US dollars", INR: "rupees", GBP: "pounds", EUR: "euros" };
const currencyName = (code: string): string => CURRENCY_NAME[code] ?? code;

/** Plan & usage for a plan that is not sold in credits (the standard plan or a set-up one). */
export function unmeteredText(standard: boolean): string {
  const credits = "Your plan is not counted in credits, so there is no credits balance to watch.";
  return standard
    ? `${credits} It is the standard plan, not a trial: it has no end date and stays until you choose another.`
    : credits;
}

/** "3 of 5", "USD 4.20 of USD 10.00", or "3 (no limit)". */
export function usageText(limit: Limit, currency: string): string {
  const show = (n: number) =>
    limit.limit === "ai_spend_month_minor" ? formatMinor(n, currency) : count(n);
  return limit.allowed === null ? `${show(limit.used)} (no limit)` : `${show(limit.used)} of ${show(limit.allowed)}`;
}

/** Share of the limit used, 0 to 100, or null when there is no limit. */
export function usedShare(limit: Limit): number | null {
  if (limit.allowed === null) return null;
  if (limit.allowed === 0) return 100;
  return Math.min(100, Math.round((limit.used / limit.allowed) * 100));
}
