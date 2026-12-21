import type { Tone } from "@mos/ui";

import { fieldLabel } from "./adaptation";

export const BRIEF_TONE: Record<string, Tone> = {
  draft: "neutral",
  in_review: "info",
  approved: "success",
  rejected: "danger",
  superseded: "neutral",
};

export const CONTENT_TONE: Record<string, Tone> = {
  draft: "neutral",
  in_qa: "info",
  approved: "success",
  rejected: "danger",
  superseded: "neutral",
};

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  in_review: "In review",
  in_qa: "Being checked",
  approved: "Approved",
  rejected: "Rejected",
  superseded: "Replaced",
};

/** Briefs first by what needs a person: in review, drafts, then the rest, newest first. */
const ORDER = ["in_review", "draft", "rejected", "approved", "superseded"];
export function byAttention<T extends { status: string; created_at: string }>(rows: readonly T[]): T[] {
  return [...rows].sort(
    (a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || b.created_at.localeCompare(a.created_at),
  );
}

/** "2027-01-05T10:00:00" → "5 Jan 2027, 10:00" (the brand's wall clock, as the API gives it). */
export function wallClock(local: string): string {
  const [day, time = ""] = local.split("T");
  const [y, m, d] = (day ?? "").split("-").map(Number);
  if (!y || !m || !d) return local;
  const month = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1];
  return `${d} ${month} ${y}${time ? `, ${time.slice(0, 5)}` : ""}`;
}

const DAY = 86_400_000;
const isoDay = (date: Date): string => date.toISOString().slice(0, 10);

/** Calendar entries a brief can be started for: from a week ago to six months ahead. */
export function entryWindow(now: Date): { from: string; to: string } {
  return { from: isoDay(new Date(now.getTime() - 7 * DAY)), to: isoDay(new Date(now.getTime() + 180 * DAY)) };
}

/** What the AI copywriter is doing with a request, in words. */
export const PRODUCTION_LABEL: Record<string, string> = {
  requested: "Asked",
  writing: "Writing",
  reviewing: "Checking",
  ready: "Ready",
  escalated: "Needs a person",
  failed: "Failed",
};

export const PRODUCTION_TONE: Record<string, Tone> = {
  requested: "info",
  writing: "info",
  reviewing: "info",
  ready: "success",
  escalated: "warning",
  failed: "danger",
};

/** What each QA check looks at, in words; AI reviews are named by their agent. */
const CHECK_LABEL: Record<string, string> = {
  prohibited_terms: "No prohibited terms",
  claims_usable: "Claims approved and valid on the day",
  figures_from_claims: "Figures come from approved claims",
  format_limits: "Within the format's limits",
  assets_usable: "Assets stored and usable",
  disclosures_present: "Required disclosures present",
  licences_valid: "Asset licences valid on the day",
  text_contrast: "Readable text contrast",
  logo_present: "Brand logo on rendered images",
  adaptation_mode: "Text matches how it was adapted",
  brand_fit: "Suits the brand's position",
};

export function checkLabel(check: { check: string; verdict?: string | null }): string {
  if (check.verdict) return "AI brand review";
  return CHECK_LABEL[check.check] ?? check.check.replaceAll("_", " ");
}

type Review = { stage: string; created_at: string };

/** The newest deterministic review and the newest AI review (stage `final`), which together
 * decide whether a version can be approved; the rest is history. Reviews come newest first. */
export function currentReviews<T extends Review>(reviews: readonly T[]): { checks?: T; ai?: T; older: T[] } {
  const checks = reviews.find((r) => r.stage !== "final");
  const ai = reviews.find((r) => r.stage === "final");
  return { checks, ai, older: reviews.filter((r) => r !== checks && r !== ai) };
}

/** The fields of a main version, in the words the editor uses. */
const VERSION_FIELD: Record<string, string> = {
  concept: "The idea",
  headline: "Headline",
  core_message: "Main message",
  body: "Text",
  cta: "What readers should do",
  media: "Pictures",
  asset_version_ids: "Pictures",
  claim_ids: "Approved statements",
};

/** What a list item is called, one by one ("Picture 1"). */
const ITEM_NAME: Record<string, string> = {
  asset_version_ids: "Picture",
  media: "Picture",
  claim_ids: "Statement",
  posts: "Post",
};

/**
 * A field a check found something in, in plain words: "core_message" is "Main message" and
 * "asset_version_ids[0]" is "Picture 1". Never the API's own name.
 */
export function checkFieldLabel(field: string): string {
  const item = /^([a-z_]+)\[(\d+)\]$/.exec(field);
  if (item) {
    const name = ITEM_NAME[item[1]!] ?? VERSION_FIELD[item[1]!] ?? fieldLabel(item[1]!);
    return `${name} ${Number(item[2]) + 1}`;
  }
  return VERSION_FIELD[field] ?? fieldLabel(field);
}

/**
 * Where a version in QA stands with its newest reviews: `failed` when the newest checks or the
 * newest AI review did not pass (the API then refuses approval, mos.creative.qa.passed),
 * `passed` when they did, `pending` before any check ran.
 */
export function qaStanding(reviews: readonly (Review & { outcome: string })[]): "pending" | "passed" | "failed" {
  const { checks, ai } = currentReviews(reviews);
  if (checks?.outcome === "failed" || ai?.outcome === "failed") return "failed";
  return checks?.outcome === "passed" ? "passed" : "pending";
}

/** The status badge of a version, saying when one in QA did not pass or is ready for a yes. */
export function versionBadge(status: string, standing: "pending" | "passed" | "failed"): { label: string; tone: Tone } {
  if (status === "in_qa" && standing === "failed") return { label: "Did not pass the checks", tone: "danger" };
  if (status === "in_qa" && standing === "passed") return { label: "Checks passed, waiting for approval", tone: "info" };
  return { label: STATUS_LABEL[status] ?? status, tone: CONTENT_TONE[status] ?? "neutral" };
}

/** What the Decision card says on a version that did not pass its checks. */
export const FAILED_CHECKS_NOTE =
  "It did not pass the checks, so it cannot be approved. See what the checks found, then make a new version with the changes.";

/**
 * A refusal with the format's limits (`over_format_limit`), its fields named in plain words
 * ("media" → "Pictures", "media[0]" → "Picture 1") before the form shows it.
 */
export function plainFieldNames<E>(error: E): E {
  if (!error || typeof error !== "object") return error;
  const problem = error as { code?: unknown; detail?: unknown };
  if (problem.code !== "over_format_limit" || !Array.isArray(problem.detail)) return error;
  const detail = (problem.detail as unknown[]).map((d) =>
    d && typeof d === "object" && typeof (d as { field?: unknown }).field === "string"
      ? { ...d, field: checkFieldLabel((d as { field: string }).field) }
      : d,
  );
  return { ...problem, detail } as E;
}
