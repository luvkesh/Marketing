import type { Tone } from "@mos/ui";

/** A trend page's stage (``mos.website.trend_flow``) in plain words, with its tone. */
export const STAGE: Record<string, { label: string; tone: Tone }> = {
  brief_draft: { label: "Brief drafted", tone: "neutral" },
  brief_review: { label: "Brief in review", tone: "info" },
  brief_rejected: { label: "Brief rejected", tone: "danger" },
  content_to_write: { label: "Content to write", tone: "neutral" },
  content_writing: { label: "Content being written", tone: "info" },
  content_review: { label: "Content in review", tone: "info" },
  post_to_write: { label: "Blog post to write", tone: "neutral" },
  post_writing: { label: "Blog post being written", tone: "info" },
  post_review: { label: "Blog post in review", tone: "info" },
  page_to_draft: { label: "Page to draft", tone: "neutral" },
  page_draft: { label: "Page drafted", tone: "neutral" },
  page_review: { label: "Page in review", tone: "info" },
  page_checks_failed: { label: "Page failed its checks", tone: "danger" },
  over_quota: { label: "Waiting: daily limit reached", tone: "warning" },
  page_rejected: { label: "Page rejected", tone: "danger" },
  page_approved: { label: "Page approved", tone: "success" },
  going_live: { label: "Going live", tone: "info" },
  live: { label: "Live, verified", tone: "success" },
  page_failed: { label: "Did not go live", tone: "danger" },
  taken_down: { label: "Taken off the site", tone: "neutral" },
  faded: { label: "Faded: no clicks", tone: "warning" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function stageOf(stage: string): { label: string; tone: Tone } {
  return STAGE[stage] ?? { label: stage.replaceAll("_", " "), tone: "neutral" };
}

/** How a person rates a trend's relevance when making it an opportunity. */
export const RELEVANCE: readonly { value: string; label: string }[] = [
  { value: "0.9", label: "Very relevant" },
  { value: "0.6", label: "Somewhat relevant" },
  { value: "0.3", label: "A little relevant" },
];

export const TREND_KIND: Record<string, string> = {
  rising: "Rising",
  emerging: "New this week",
};

/** Days after its window ends that a trend is still current news (bug t2-5). */
export const STALE_AFTER_DAYS = 14;

const dayNumber = (iso: string) => Math.floor(Date.parse(`${iso}T00:00:00Z`) / 86_400_000);

/** Whether a trend's newest window ended too long before today to act on as current. */
export function isStale(currentEnd: string, today: string): boolean {
  return dayNumber(today) - dayNumber(currentEnd) > STALE_AFTER_DAYS;
}

/**
 * A trend's kind in words. An old one is not "New this week": it names its window instead,
 * since the sync may have stopped since (bug t2-5).
 */
export function trendKind(kind: string, window: string, stale: boolean): string {
  if (kind === "emerging") return stale ? `New in ${window}` : "New this week";
  return TREND_KIND[kind] ?? kind;
}

/** The reasons a person can give for dismissing a trend. */
export const DISMISS_REASONS: readonly string[] = [
  "A search for our own brand",
  "Not about what we sell",
  "A one-off, not a trend",
  "We have this covered already",
  "Too old to act on",
];

/** A count, or "not listed" when the source did not list it (which is not zero). */
export function count(value: number | null | undefined): string {
  return value === null || value === undefined
    ? "not listed"
    : value.toLocaleString("en-US");
}
