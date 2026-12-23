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
