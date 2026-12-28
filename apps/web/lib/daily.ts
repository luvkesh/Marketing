/**
 * The morning page, "The Daily Grow" (owner, 2026-12-28): one page every morning with what
 * waits for you, yesterday's numbers against the day before, where yesterday's sales came
 * from, yesterday's posts, what is trending and what is on today's calendar. The numbers
 * come from the API's `GET …/daily-page` (`daily@1`, mos.marketing_review.daily), worked
 * out when read; the rest from the pages that own them. Its name lives here alone, so it is
 * changed in one place.
 */
import type { components } from "@mos/api-client";

export const DAILY_NAME = "The Daily Grow";
export const DAILY_LINE = "Your business on one page, every morning.";

export type DailyPage = components["schemas"]["DailyPageOut"];

/** A number in the MetricValue envelope, as the page receives it. */
export interface Envelope {
  status: string;
  value: string | null;
  unit: string;
  currency: string | null;
  classification: string;
  reason?: string | null;
  provisional?: boolean;
  data_realm?: string | null;
}

/** One of the page's numbers: a KPI, ad spend or orders in one currency. */
export interface DailyNumber {
  key: string;
  kind: "kpi" | "spend" | "orders";
  label: string;
  higher_is_better?: boolean;
  yesterday: Envelope;
  day_before: Envelope;
  value_yesterday?: Envelope;
  value_day_before?: Envelope;
  change: Envelope;
}

/** "Monday 28 December 2026" for a plain date (the API's `today`, already the brand's day). */
export function longDate(day: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${day}T00:00:00Z`));
}

/** "Sunday 27 December" for yesterday, the day the numbers are for. */
export function shortDate(day: string): string {
  return new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).format(
    new Date(`${day}T00:00:00Z`),
  );
}

export interface ChangeWords {
  text: string;
  /** Whether the move is good news, bad news, or neither (no change, or no number). */
  tone: "up" | "down" | "flat" | "none";
}

/**
 * The change against the day before in words: "Up 12.5% on the day before". With no number
 * the reason is said instead (missing is not zero). A rise in a number where lower is better
 * (cost per click) is bad news, so the tone follows `higherIsBetter`, not the arrow.
 */
export function changeWords(change: Envelope, higherIsBetter = true): ChangeWords {
  if (change.status !== "ok" || change.value === null) {
    const why = change.reason ?? "";
    if (why.includes("before was zero")) return { text: "None the day before, so no change to show", tone: "none" };
    return { text: "No change to show: a day has no number yet", tone: "none" };
  }
  const pct = Number(change.value);
  if (pct === 0) return { text: "Same as the day before", tone: "flat" };
  const size = Math.abs(pct).toLocaleString("en-US", { maximumFractionDigits: 1 });
  const good = pct > 0 === higherIsBetter;
  return { text: `${pct > 0 ? "Up" : "Down"} ${size}% on the day before`, tone: good ? "up" : "down" };
}

/** The numbers in the order the page shows them: goals' KPIs, then orders, then ad spend. */
export function split(numbers: readonly DailyNumber[]): { kpis: DailyNumber[]; orders: DailyNumber[]; spend: DailyNumber[] } {
  return {
    kpis: numbers.filter((n) => n.kind === "kpi"),
    orders: numbers.filter((n) => n.kind === "orders"),
    spend: numbers.filter((n) => n.kind === "spend"),
  };
}

/** Whether any number of the day has a value: when none has, the page says so once. */
export function anyNumber(numbers: readonly DailyNumber[]): boolean {
  return numbers.some((n) => n.yesterday.status === "ok" || n.value_yesterday?.status === "ok");
}

/** The lead story's headline: the first thing to do, or that nothing waits. */
export function leadHeadline(actions: readonly { title: string }[], waiting: number | null): string {
  const first = actions[0];
  if (first) return first.title;
  if (waiting && waiting > 0) return `${waiting} thing${waiting === 1 ? "" : "s"} wait${waiting === 1 ? "s" : ""} for you`;
  return "A quiet morning";
}

/** Requests shown under "Waiting on you"; the rest are one click away on Approvals. */
export const WAITING_SHOWN = 5;

/**
 * Which waiting requests get an Approve button here: low-risk ones that are not this
 * person's own (a request of one's own is decided on its own page, where the self-approval
 * rule is explained). Everything else opens its page.
 */
export function approvableHere(a: { low_risk: boolean; status: string }, own: boolean): boolean {
  return a.status === "pending" && a.low_risk && !own;
}

/** The page's data: real numbers unless the sample switch asks for demo ones. */
export function realmOf(sample: string | string[] | undefined): "live" | "demo" {
  return (Array.isArray(sample) ? sample[0] : sample) === "1" ? "demo" : "live";
}
