/**
 * KPI trends on the Analytics page: reading the trend filters from the URL, labelling
 * calendar buckets, and laying out the line chart. Values arrive as exact decimal strings;
 * they become numbers here only to place marks, while every label shows the exact string.
 */
import { formatMetric } from "./metrics";
import { moneyLocale } from "./money";
import { countLocale } from "@/lib/numbers";

export const GRANULARITIES = ["day", "week", "month"] as const;
export type Granularity = (typeof GRANULARITIES)[number];
export const GRANULARITY_LABEL: Record<Granularity, string> = {
  day: "Day",
  week: "Week (Monday to Sunday)",
  month: "Month",
};

export interface TrendQuery {
  kpi: string;
  by: Granularity;
  from: string;
  to: string;
  realm: "live" | "demo";
  channel: string | null;
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;
const KEY = /^[a-z][a-z0-9_]{0,63}$/;
const CHANNEL = /^[a-z0-9_.:-]{1,40}$/;

/** The trend the URL asks for (`trend`, `by`, `from`, `to`, `data`, `channel`), or null. */
export function trendQuery(
  params: Record<string, string | undefined>,
  window: { start: string; end: string },
): TrendQuery | null {
  const kpi = params.trend;
  if (!kpi || !KEY.test(kpi)) return null;
  const by = GRANULARITIES.find((g) => g === params.by) ?? "day";
  const from = params.from && DATE.test(params.from) ? params.from : window.start;
  const to = params.to && DATE.test(params.to) ? params.to : window.end;
  const channel = params.channel && CHANNEL.test(params.channel) ? params.channel : null;
  return { kpi, by, from, to, realm: params.data === "demo" ? "demo" : "live", channel };
}

/** The query string that shows this trend, for links and for returning after an action. */
export function trendSearch(q: TrendQuery): string {
  const search = new URLSearchParams({ trend: q.kpi, by: q.by, from: q.from, to: q.to, data: q.realm });
  if (q.channel) search.set("channel", q.channel);
  return search.toString();
}

/** The fields of the trend form; it sends them itself, so they are not carried along. */
export const TREND_FIELDS = ["trend", "by", "from", "to", "data", "channel"] as const;

/**
 * The address's parameters other than `omit`, in order, as pairs: the Results page's forms
 * carry them along so the Real/Sample switch (`sample`) and the period (`days`) of the key
 * numbers stay as they were after "Calculate" or "Show trend".
 */
export function keptParams(
  query: Record<string, string | string[] | undefined>,
  omit: readonly string[],
): [string, string][] {
  return Object.entries(query).flatMap(([k, v]) =>
    omit.includes(k) || v === undefined ? [] : (Array.isArray(v) ? v : [v]).map((x): [string, string] => [k, x]),
  );
}

/**
 * The query string to come back to after storing a calculation (which then adds its own
 * `calculation`): the address as it is, with the trend on screen written out in full.
 */
export function returnSearch(query: Record<string, string | string[] | undefined>, trend: TrendQuery | null): string {
  const search = new URLSearchParams(keptParams(query, trend ? [...TREND_FIELDS, "calculation"] : ["calculation"]));
  if (trend) for (const [k, v] of new URLSearchParams(trendSearch(trend))) search.append(k, v);
  return search.toString();
}

/** The query string to open after storing calculation `id`, from `returnSearch`. */
export function withCalculation(back: string, id: string): string {
  const search = new URLSearchParams(back);
  search.set("calculation", id);
  return search.toString();
}

const dayFormat = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
const shortDay = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short" });
const monthFormat = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", month: "short", year: "numeric" });
const utc = (iso: string) => new Date(`${iso}T00:00:00Z`);

/** A bucket in words: "2 Nov 2026", "Week of 2 Nov 2026", "Nov 2026". */
export function bucketLabel(start: string, by: Granularity): string {
  if (by === "month") return monthFormat.format(utc(start));
  const day = dayFormat.format(utc(start));
  return by === "week" ? `Week of ${day}` : day;
}

/** A bucket on the x axis, kept short: "2 Nov" or "Nov 2026". */
export function axisLabel(start: string, by: Granularity): string {
  return by === "month" ? monthFormat.format(utc(start)) : shortDay.format(utc(start));
}

/** Round tick values (steps of 1, 2, 2.5 or 5 times a power of ten) covering lo..hi, zero included. */
export function niceTicks(lo: number, hi: number, target = 4): number[] {
  let min = Math.min(0, lo);
  let max = Math.max(0, hi);
  if (min === max) max = min + 1;
  const raw = (max - min) / target;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? 10 * power;
  min = Math.floor(min / step) * step;
  max = Math.ceil(max / step) * step;
  const ticks: number[] = [];
  for (let v = min; v <= max + step / 2; v += step) ticks.push(Number(v.toPrecision(12)));
  return ticks;
}

/** A tick in the KPI's unit, compact from ten thousand up ("1.5%", "₹12K", "3×"). */
export function tickLabel(value: number, unit: string, currency: string | null): string {
  const compact = Math.abs(value) >= 10_000;
  const options: Intl.NumberFormatOptions = compact
    ? { notation: "compact", maximumFractionDigits: 1 }
    : { maximumFractionDigits: 2 };
  if (unit === "currency" && currency) {
    return new Intl.NumberFormat(moneyLocale(currency), { ...options, style: "currency", currency }).format(value);
  }
  const n = new Intl.NumberFormat(countLocale(), options).format(value);
  if (unit === "percent") return `${n}%`;
  if (unit === "ratio") return `${n}×`;
  return n;
}

export interface TrendPoint {
  start: string;
  end: string;
  /** The exact decimal string, or null when the point is unavailable. */
  value: string | null;
  reason: string | null;
  classification: string;
  provisional: boolean;
  currency: string | null;
  /** Days in the bucket, and days its data covers: fewer means a partial bucket. */
  days: number;
  daysWithData: number;
}

/** "Partial: data for 1 of 7 days", or null when the bucket is whole or has no value. */
export function partialNote(point: TrendPoint): string | null {
  if (point.value === null || point.daysWithData >= point.days) return null;
  return `Partial: data for ${point.daysWithData} of ${point.days} ${point.days === 1 ? "day" : "days"}`;
}

export interface Layout {
  width: number;
  height: number;
  /** Room right of the plot for the value at the end of the line (less on narrow charts). */
  endRoom: number;
  plot: { left: number; right: number; top: number; bottom: number };
  xs: number[];
  /** Null where the point is unavailable: the line breaks there, it never drops to zero. */
  ys: (number | null)[];
  ticks: { value: number; y: number }[];
  /** Runs of consecutive available points. */
  runs: number[][];
  /** Solid paths: consecutive whole buckets. */
  solid: number[][];
  /** Dashed segments: those that touch a partial bucket, so it never reads as a drop. */
  dashed: [number, number][];
  /** Points drawn as dots: all when they are few, otherwise those a line cannot show. */
  dots: number[];
  /** Partial buckets, drawn as hollow dots. */
  partial: number[];
  last: number | null;
  xLabels: number[];
}

const MAX_DOTS = 31;
const X_LABELS = 6;
/** Room right of the plot for the value at the end of the line. */
export const END_LABEL_ROOM = 80;
/** Below this width (a phone card) the margins shrink and the end value sits above its dot. */
const NARROW = 480;

/**
 * The chart's height for a card `width` CSS px wide: a third of the width, between 180 and
 * 240, so a phone chart stays tall enough to read while a desktop chart keeps 720x240.
 */
export function chartHeight(width: number): number {
  return Math.round(Math.min(240, Math.max(180, width / 3)));
}

/**
 * Lays the chart out in CSS px: pass the card's real width so labels keep their size on
 * phones instead of the whole drawing being scaled down.
 */
export function layout(points: TrendPoint[], width = 720, height = 240): Layout {
  const narrow = width < NARROW;
  const endRoom = narrow ? 16 : END_LABEL_ROOM;
  const plot = { left: narrow ? 52 : 64, right: width - endRoom, top: narrow ? 28 : 16, bottom: height - 28 };
  const n = points.length;
  const xs = points.map((_, i) =>
    n === 1 ? (plot.left + plot.right) / 2 : plot.left + (i * (plot.right - plot.left)) / (n - 1),
  );
  const values = points.map((p) => (p.value === null ? null : Number(p.value)));
  const present = values.filter((v): v is number => v !== null && Number.isFinite(v));
  const tickValues = niceTicks(present.length ? Math.min(...present) : 0, present.length ? Math.max(...present) : 0);
  const lo = tickValues[0]!;
  const hi = tickValues[tickValues.length - 1]!;
  const y = (v: number) => plot.bottom - ((v - lo) / (hi - lo)) * (plot.bottom - plot.top);
  const ys = values.map((v) => (v === null || !Number.isFinite(v) ? null : y(v)));

  const runs: number[][] = [];
  let run: number[] = [];
  ys.forEach((v, i) => {
    if (v === null) {
      if (run.length) runs.push(run);
      run = [];
    } else run.push(i);
  });
  if (run.length) runs.push(run);

  const isPartial = points.map((p) => partialNote(p) !== null);
  const solid: number[][] = [];
  const dashed: [number, number][] = [];
  for (const r of runs) {
    let current = [r[0]!];
    for (let k = 1; k < r.length; k++) {
      const a = r[k - 1]!;
      const b = r[k]!;
      if (isPartial[a] || isPartial[b]) {
        if (current.length > 1) solid.push(current);
        dashed.push([a, b]);
        current = [b];
      } else current.push(b);
    }
    if (current.length > 1) solid.push(current);
  }

  const available = ys.flatMap((v, i) => (v === null ? [] : [i]));
  const last = available.length ? available[available.length - 1]! : null;
  const isolated = runs.filter((r) => r.length === 1).map((r) => r[0]!);
  const partial = available.filter((i) => isPartial[i]);
  const dots =
    n <= MAX_DOTS
      ? available
      : [...new Set([...isolated, ...partial, ...(last === null ? [] : [last])])].sort((a, b) => a - b);

  // Evenly spaced labels that always include the first and last bucket, never crowded.
  // About one label per 90px of width ("22 Nov" is ~40px), at least two and at most six.
  const maxLabels = Math.max(2, Math.min(X_LABELS, Math.floor(width / 90)));
  const every = Math.max(1, Math.ceil((n - 1) / (maxLabels - 1)));
  const xLabels: number[] = [];
  for (let i = 0; i < n; i += every) xLabels.push(i);
  if (n && xLabels[xLabels.length - 1] !== n - 1) {
    if (xLabels.length > 1 && n - 1 - xLabels[xLabels.length - 1]! < every / 2) xLabels.pop();
    xLabels.push(n - 1);
  }

  return {
    width,
    height,
    endRoom,
    plot,
    xs,
    ys,
    ticks: tickValues.map((value) => ({ value, y: y(value) })),
    runs,
    solid,
    dashed,
    dots,
    partial,
    last,
    xLabels,
  };
}

/** Index of the point nearest an x position, for the crosshair. */
export function nearest(xs: number[], x: number): number {
  let best = 0;
  xs.forEach((px, i) => {
    if (Math.abs(px - x) < Math.abs(xs[best]! - x)) best = i;
  });
  return best;
}

/** One sentence for the chart's accessible name and the readout. */
export function describePoint(point: TrendPoint, unit: string, by: Granularity): string {
  const when = bucketLabel(point.start, by);
  if (point.value === null) return `${when}: unavailable (${point.reason ?? "no reason given"})`;
  const value = formatMetric(point.value, unit, point.currency);
  const partial = partialNote(point);
  return `${when}: ${value}${point.provisional ? ", may still change" : ""}${partial ? `, ${partial.toLowerCase()}` : ""}`;
}

export function summary(name: string, points: TrendPoint[], by: Granularity): string {
  const available = points.filter((p) => p.value !== null).length;
  const first = points[0];
  const lastPoint = points[points.length - 1];
  if (!first || !lastPoint) return `${name}: no points`;
  return `${name} by ${by}, ${bucketLabel(first.start, by)} to ${bucketLabel(lastPoint.start, by)}: ${available} of ${points.length} points available.`;
}
