/**
 * A site's Core Web Vitals (backlog 6.3.1). Field numbers are what real Chrome users
 * experienced (the Chrome UX Report: the 75th percentile over 28 days); a lab run is one
 * test load of one page (PageSpeed Insights). They are shown apart, never combined, and
 * neither are phones and desktops.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { formatMetric } from "@/lib/metrics";
import { dayLabel } from "@/lib/periods";

export type FormFactor = Schemas["VitalsReadingOut"]["form_factor"];
// Structural, so the generated response types (whose MetricValue period is a tuple in one
// place and a list in another) both fit.
type Value = Pick<Schemas["MetricValue"], "kpi" | "status" | "value" | "unit" | "reason">;
export interface VitalsReading {
  form_factor: FormFactor;
  values: Value[];
  as_of: string | null;
  first_date: string | null;
  analysed_at: string | null;
  sync_run_id: string | null;
}
export interface VitalsAddress {
  url: string;
  kind: "origin" | "page";
  field: VitalsReading[];
  lab: VitalsReading[];
}
export interface SiteVitals {
  origin: string;
  reason: string | null;
  account: Schemas["VitalsAccountOut"] | null;
  addresses: VitalsAddress[];
}
export type Metric = "lcp" | "inp" | "cls" | "tbt";

export const FORM_FACTOR_LABEL: Record<FormFactor, string> = { phone: "Phones", desktop: "Desktops" };

export const METRIC_LABEL: Record<Metric, string> = {
  lcp: "Largest Contentful Paint",
  inp: "Interaction to Next Paint",
  cls: "Cumulative Layout Shift",
  tbt: "Total Blocking Time",
};
export const FIELD_ORDER: readonly Metric[] = ["lcp", "inp", "cls"];
export const LAB_ORDER: readonly Metric[] = ["lcp", "tbt", "cls"];

/** The metric a vitals KPI measures: `field_lcp_p75_phone` and `lab_lcp_phone` are both LCP. */
export function metricOf(kpi: string): Metric | null {
  const part = kpi.split("_")[1];
  return part === "lcp" || part === "inp" || part === "cls" || part === "tbt" ? part : null;
}

/** One reading's value for a metric, if it has one. */
export function valueFor(reading: VitalsReading, metric: Metric): Value | undefined {
  return reading.values.find((v) => metricOf(v.kpi) === metric);
}

/**
 * Google's thresholds at the 75th percentile, for field numbers only (web.dev, "Defining
 * the Core Web Vitals metrics thresholds", read 2026-12-14): good at or under the first,
 * poor over the second.
 */
const THRESHOLDS: Partial<Record<Metric, readonly [number, number]>> = {
  lcp: [2500, 4000],
  inp: [200, 500],
  cls: [0.1, 0.25],
};

export type Rating = "good" | "needs_improvement" | "poor";

export const RATING: Record<Rating, { label: string; tone: Tone }> = {
  good: { label: "Good", tone: "success" },
  needs_improvement: { label: "Needs improvement", tone: "warning" },
  poor: { label: "Poor", tone: "danger" },
};

/** How a field number compares with Google's thresholds; lab numbers are not rated. */
export function rating(value: Value | undefined): Rating | null {
  if (!value || value.status !== "ok" || value.value === null || !value.kpi.startsWith("field_")) return null;
  const metric = metricOf(value.kpi);
  const limits = metric ? THRESHOLDS[metric] : undefined;
  if (!limits) return null;
  const n = Number(value.value);
  if (!Number.isFinite(n)) return null;
  if (n <= limits[0]) return "good";
  return n <= limits[1] ? "needs_improvement" : "poor";
}

/** "2,400 ms", "0.08", or "unavailable". */
export function shown(value: Value | undefined): string {
  if (!value || value.status !== "ok" || value.value === null) return "unavailable";
  return formatMetric(value.value, value.unit, null);
}

/** An address as people typed it: /होटल, not /%E0%A4%B9…; left as it is when it does not decode. */
export function readable(url: string): string {
  try {
    return decodeURI(url);
  } catch {
    return url;
  }
}

/** A page of the origin by its path (decoded), or the whole address for another site. */
export function pagePath(origin: string, url: string): string {
  return readable(url.startsWith(origin) ? url.slice(origin.length) || "/" : url);
}

/** The address as people read it: the whole site, or the page's path. */
export function addressLabel(origin: string, address: VitalsAddress): string {
  if (address.kind === "origin") return "Whole site";
  return pagePath(origin, address.url);
}

/** What a reading covers: "28 days to 13 Dec 2026" (field) or "Run 14 Dec 2026, 15:00" (lab). */
export function readingWhen(reading: VitalsReading, kind: "field" | "lab", when: (iso: string) => string): string {
  if (kind === "lab") return reading.analysed_at ? `Run ${when(reading.analysed_at)}` : "No lab run yet";
  if (!reading.as_of) return "Not read yet";
  return reading.first_date ? `${dayLabel(reading.first_date)} to ${dayLabel(reading.as_of)}` : `As of ${dayLabel(reading.as_of)}`;
}

/** The reason a reading has no numbers, when all of them are unavailable for the same one. */
export function readingReason(reading: VitalsReading): string | null {
  if (reading.values.some((v) => v.status === "ok")) return null;
  const reasons = new Set(reading.values.map((v) => v.reason ?? ""));
  return reasons.size === 1 ? ([...reasons][0] ?? null) || null : null;
}

/** Pages typed one per line (paths or full addresses), without blanks or repeats. */
export function pagesFrom(text: string): string[] {
  const seen: string[] = [];
  for (const line of text.split(/\r?\n/)) {
    const page = line.trim();
    if (page && !seen.includes(page)) seen.push(page);
  }
  return seen;
}

/** A sentence's first letter in capitals (problem titles from the API start in lower case). */
export function sentence(text: string): string {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

/** The address a page problem names (the API's detail ``{"url": …}``), or null. */
export function problemUrl(detail: unknown): string | null {
  if (!detail || typeof detail !== "object" || Array.isArray(detail)) return null;
  const url = (detail as Record<string, unknown>).url;
  return typeof url === "string" && url.trim() ? url.trim() : null;
}
