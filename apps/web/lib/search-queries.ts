/**
 * Search Console queries (backlog 3.1.6): a brand's search terms and per-query reports that
 * measurement computes in code. A query is branded when it contains a term as whole words;
 * without terms the branded split is unavailable, never zero.
 */
import type { Schemas } from "@mos/api-client";
import { count as plainCount } from "@/lib/numbers";

export type Term = Schemas["SearchTermOut"];
export type Report = Schemas["SearchQueryReportOut"];
export type ReportSummary = Schemas["SearchQueryReportSummary"];
export type Totals = Schemas["SearchQueryTotalsOut"];
export type QueryRow = Schemas["SearchQueryRowOut"];


/** "12 searches · 340 clicks · 4,500 times shown · 7.56% clicked · place 5.3 in results". */
export function totalsLine(t: Totals | null | undefined): string {
  if (!t) return "Not available: add your name as people search it first.";
  const parts = [
    `${plainCount(t.queries)} search${t.queries === 1 ? "" : "es"}`,
    `${plainCount(t.clicks)} clicks`,
    `${plainCount(t.impressions)} times shown`,
  ];
  if (t.ctr !== null) parts.push(`${t.ctr}% clicked`);
  if (t.position !== null) parts.push(`place ${t.position} in results`);
  return parts.join(" · ");
}

/** A count as the business's country writes it ("4,500"; "1,00,000" in India). */
export function formatCount(n: number): string {
  return plainCount(n);
}

export function brandedLabel(branded: boolean | null): string {
  if (branded === null) return "Not sorted";
  return branded ? "Your name" : "Other";
}

/** The report's period as research titles it ("2026-10-01 to 2026-10-03"). */
export function periodOf(r: Pick<ReportSummary, "period_start" | "period_end">): string {
  return `${r.period_start} to ${r.period_end}`;
}

/** The research source title a cited report gets (mos.research.service.add_query_report). */
export function sourceTitle(r: Pick<ReportSummary, "period_start" | "period_end">): string {
  return `Search queries, ${periodOf(r)}`;
}

function iso(d: Date): string {
  return d.toISOString().slice(0, 10);
}

/**
 * The 28 days ending four days ago: Search Console finalizes days after a delay, so the
 * latest days are often not there yet.
 */
export function defaultPeriod(today: Date): { start: string; end: string } {
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - 4));
  const start = new Date(end);
  start.setUTCDate(end.getUTCDate() - 27);
  return { start: iso(start), end: iso(end) };
}
