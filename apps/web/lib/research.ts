import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type Finding = Schemas["ResearchFindingOut"];
export type Source = Schemas["ResearchSourceOut"];
export type Citation = Schemas["ResearchCitationIn"];
export type Grade = Finding["evidence_grade"];
export type Capture = Schemas["ResearchCaptureOut"];

export const GRADES: readonly Grade[] = ["A", "B", "C", "D"];

/** What each evidence grade stands for, strongest first (mirrors mos.research GRADE_CAPS). */
export const GRADE_MEANING: Record<Grade, string> = {
  A: "measured or calculated from the brand's own data",
  B: "the brand's own verified documents, or numbers a source may still revise",
  C: "published references, estimates and proxies",
  D: "forecasts",
};

/** Short labels for the grade picker. */
export const GRADE_SHORT: Record<Grade, string> = {
  A: "measured or calculated",
  B: "own verified documents",
  C: "published or estimated",
  D: "forecast",
};

export const GRADE_TONE: Record<Grade, Tone> = { A: "success", B: "info", C: "neutral", D: "warning" };

export const KIND_LABEL: Record<string, string> = {
  reference: "Reference",
  knowledge_document: "Knowledge document",
  metric_calculation: "Calculated result",
  web_page: "Web page",
  search_query_report: "Search queries",
  query_page_signal: "Search queries by page",
  trend_signal: "Rising search",
  page_refresh_signal: "Page that needs a refresh",
};

/** The API's limit on sources per finding. */
export const MAX_CITATIONS = 20;

/** Findings grouped by topic (A to Z); within a topic the most relevant first, then the newest. */
export function byTopic(findings: readonly Finding[]): [string, Finding[]][] {
  const groups = new Map<string, Finding[]>();
  for (const f of findings) groups.set(f.topic, [...(groups.get(f.topic) ?? []), f]);
  return [...groups.entries()]
    .sort(([a], [b]) => a.localeCompare(b, "en", { sensitivity: "base" }))
    .map(([topic, items]) => [
      topic,
      [...items].sort(
        (a, b) => Number(b.relevance) - Number(a.relevance) || b.created_at.localeCompare(a.created_at),
      ),
    ]);
}

/** The strongest grade these sources allow; null with no sources. */
export function bestAllowed(sources: readonly Pick<Source, "max_grade">[]): Grade | null {
  if (sources.length === 0) return null;
  return sources.reduce<Grade>((best, s) => (GRADES.indexOf(s.max_grade) < GRADES.indexOf(best) ? s.max_grade : best), "D");
}

/** "0.80" → "80%". */
export function percent(relevance: string | number): string {
  return `${Math.round(Number(relevance) * 100)}%`;
}

/** A relevance typed as a percentage ("80", "80%") → the API's 0–1 decimal ("0.80"); null if not 0–100. */
export function relevanceValue(input: string): string | null {
  const t = input.trim().replace(/%$/, "").trim();
  if (!/^\d{1,3}(\.\d+)?$/.test(t)) return null;
  const n = Number(t);
  if (n < 0 || n > 100) return null;
  return (Math.round(n) / 100).toFixed(2);
}

/**
 * When a source was read, from a date field. Midnight UTC that day; if that is still ahead
 * (today, read from a time zone east of UTC), the current time instead, since the API refuses
 * a retrieval date in the future. A date further ahead is passed on for the API to refuse.
 */
export function retrievedAt(date: string, now: Date): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
  const midnight = new Date(`${date}T00:00:00Z`);
  if (Number.isNaN(midnight.getTime())) return null;
  const ahead = midnight.getTime() - now.getTime();
  if (ahead > 0 && ahead < 24 * 60 * 60 * 1000) return now.toISOString();
  return midnight.toISOString();
}

/** The sources ticked in the finding form, each with its optional page and quote. */
export function citationsFrom(form: FormData): Citation[] {
  const seen = new Set<string>();
  const out: Citation[] = [];
  for (const raw of form.getAll("source")) {
    const id = String(raw);
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const locator = String(form.get(`locator-${id}`) ?? "").trim();
    const quote = String(form.get(`quote-${id}`) ?? "").trim();
    out.push({ source_id: id, ...(locator ? { locator } : {}), ...(quote ? { quote } : {}) });
  }
  return out;
}

/** A day as people in India read it ("12 Dec 2026"). */
/**
 * Who recorded a finding, after "by": "you", the person's name, or "a person" when the team
 * cannot be read (a one-person business is not a "team", so the words do not say one).
 */
export function recordedBy(
  f: { created_by_type: string; created_by_id?: string | null },
  me: string,
  names: Readonly<Record<string, string>>,
): string {
  if (f.created_by_type === "agent") return "the AI researcher";
  if (f.created_by_id && f.created_by_id === me) return "you";
  return (f.created_by_id && names[f.created_by_id]) || "a person";
}

/**
 * "17 Dec 2026" on the brand's clock: pass the brand's zone (lib/brand-time.ts). Pages that
 * do not pass one yet still read India time.
 */
export function day(iso: string, timeZone = "Asia/Kolkata"): string {
  return new Date(iso).toLocaleDateString("en-IN", {
    timeZone,
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

/** Where a person can open a source, or null when it has no page in the product or online. */
export function sourceHref(source: Source, base: string): string | null {
  // The API accepts only http(s) links; checked again here because it becomes an href.
  if (source.kind === "reference" || source.kind === "web_page") {
    return source.url && /^https?:\/\//i.test(source.url) ? source.url : null;
  }
  if (source.kind === "knowledge_document" && source.knowledge_document_id) {
    return `${base}/knowledge/documents/${source.knowledge_document_id}/download`;
  }
  if (source.kind === "metric_calculation" && source.metric_calculation_id) {
    return `${base}/analytics?calculation=${source.metric_calculation_id}`;
  }
  return null;
}

/** The page as it was read when captured (its text), through the app's download route. */
export function snapshotHref(source: Source, base: string): string | null {
  return source.has_snapshot ? `${base}/research/sources/${source.id}/snapshot` : null;
}

/** Why a capture was refused or failed, or why a URL was not taken (mos.research.fetch codes). */
const CAPTURE_REASON: Record<string, string> = {
  robots_txt: "The site's reading rules (robots.txt) do not allow this page to be read.",
  private_address: "The address is not on the public internet.",
  too_large: "The page is larger than 2 MB.",
  unsupported_type: "Only HTML and plain-text pages can be captured.",
  http_status: "The site answered with an error.",
  no_text: "The page has no readable text. It may need JavaScript, which is not run.",
  unreadable: "The page could not be read as text.",
  undecodable: "The page's compression could not be read.",
  unknown_host: "There is no site with that name.",
  too_many_redirects: "The page redirects too many times.",
  url_too_long: "The address is too long.",
  invalid_url: "That is not a web address.",
  unsupported_scheme: "Only http and https addresses can be captured.",
  credentials_in_url: "Remove the user name and password from the address.",
  port_not_allowed: "Only the standard web ports (80 and 443) are allowed.",
  unreachable: "The site could not be reached.",
  timeout: "The site took too long to answer.",
  dns: "The site's name could not be looked up.",
  robots_unreachable: "The site's reading rules (robots.txt) could not be read, so the page was not fetched.",
  capture_error: "Something went wrong reading the page.",
};

export function captureReason(reason: string | null, detail?: string | null): string {
  const text = (reason ? CAPTURE_REASON[reason] : undefined) ?? "The page could not be captured.";
  return reason === "http_status" && detail ? `${text.slice(0, -1)} (status ${detail}).` : text;
}

export const CAPTURE_STATUS: Record<Capture["status"], { label: string; tone: Tone }> = {
  requested: { label: "Reading", tone: "info" },
  captured: { label: "Captured", tone: "success" },
  refused: { label: "Refused", tone: "warning" },
  failed: { label: "Failed", tone: "danger" },
};
