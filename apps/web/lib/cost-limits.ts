import { formatMinor } from "./money";

/**
 * Why a new AI spend limit does not fit the other one, or null: a monthly limit below the
 * daily one leaves the daily limit unreachable. 0 always passes: it turns the AI off.
 */
export function limitClash(period: "day" | "month", limit: number, other: number | undefined): string | null {
  if (limit === 0 || other === undefined || other === 0) return null;
  if (period === "month" && limit < other) {
    return `The monthly limit can't be below the daily limit (${formatMinor(other, "USD")}). Lower the daily limit first.`;
  }
  if (period === "day" && limit > other) {
    return `The daily limit can't be above the monthly limit (${formatMinor(other, "USD")}). Raise the monthly limit first.`;
  }
  return null;
}

/**
 * How an AI spend limit stands, for the Spend limits card: a limit of 0 is the AI turned off
 * for the period, not a limit reached; else what is used of the limit and whether it is reached.
 */
export function quotaState(
  q: { period: "day" | "month"; limit_minor: number; exceeded: boolean; currency: string },
  used: string,
): { badge: { label: string; tone: "danger" | "neutral" } | null; line: string } {
  if (q.limit_minor === 0) {
    const when = q.period === "day" ? "today" : "this month";
    return { badge: { label: "AI off", tone: "neutral" }, line: `The AI is off for ${when}: the limit is ${formatMinor(0, q.currency)}` };
  }
  return {
    badge: q.exceeded ? { label: "Limit reached", tone: "danger" } : null,
    line: `${used} of ${formatMinor(q.limit_minor, q.currency)}`,
  };
}

type Quota = { period: "day" | "month"; limit_minor: number; currency: string; source: "default" | "organization" | "plan" };

/**
 * What follows a limit on the Spend limits card: where it comes from, and for a daily limit
 * above the monthly one (the plan lowered the month after the day was set), that the monthly
 * limit stops the AI first, so the daily one cannot be reached.
 */
export function quotaNote(q: Quota, quotas: readonly Quota[]): string {
  const month = quotas.find((o) => o.period === "month");
  if (q.period === "day" && month && month.limit_minor > 0 && q.limit_minor > month.limit_minor) {
    const whose = month.source === "plan" ? "your plan’s monthly limit" : "the monthly limit";
    return ` (above ${whose} of ${formatMinor(month.limit_minor, month.currency)}, which stops the AI first)`;
  }
  if (q.source === "default") return " (platform default)";
  if (q.source === "plan") return " (your plan’s limit)";
  return "";
}

const NAME = { day: "Daily", month: "Monthly" } as const;

/**
 * What the owner reads once a limit is saved. A monthly limit above what the plan allows is
 * kept, but the plan's is the one that counts: say so, and how to go higher.
 */
export function limitSetMessage(period: "day" | "month", asked: number, saved: Quota): string {
  if (saved.source === "plan" && saved.limit_minor < asked) {
    const cap = formatMinor(saved.limit_minor, saved.currency);
    return `Your plan allows at most ${cap} of AI spend a month, so the monthly limit is ${cap}. To go higher, choose a bigger plan on Plan and usage.`;
  }
  return `${NAME[period]} limit set to ${formatMinor(saved.limit_minor, saved.currency)}.`;
}
