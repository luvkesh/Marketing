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
