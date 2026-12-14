/**
 * The brand's own website (backlog 3.2.1): an owner has the site read into research, and the
 * brand profiler proposes guideline sections from the pages it read. Its proposals wait on
 * the Guidelines page; none changes the brand's guidelines without a person.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { captureReason } from "@/lib/research";

export type SiteRead = Schemas["ResearchSiteReadOut"];
export type SiteReadDetail = Schemas["ResearchSiteReadDetailOut"];
export type ProfileDraft = Schemas["ResearchProfileDraftOut"];
export type ProfileProposal = Schemas["ResearchProfileProposalOut"];

/** The brand profiler's id (its page is under AI workforce). */
export const PROFILER = "d2.brand_profiler";
/** Most pages one read takes (mos.research.site.MAX_PAGES). */
export const MAX_PAGES = 50;
/** Who may have the site read (`brand.site_read`): owners only, not admins. */
export const SITE_READ_ROLES: readonly string[] = ["owner"];
/** Who may ask for guideline proposals (`guidelines.write`). */
export const GUIDELINE_ROLES: readonly string[] = ["owner", "admin", "marketer"];

export const READ_STATUS: Record<SiteRead["status"], { label: string; tone: Tone }> = {
  requested: { label: "Waiting", tone: "info" },
  reading: { label: "Reading", tone: "info" },
  read: { label: "Read", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

export const DRAFT_STATUS: Record<ProfileDraft["status"], { label: string; tone: Tone }> = {
  requested: { label: "Asked", tone: "info" },
  drafting: { label: "Being drafted", tone: "info" },
  proposed: { label: "Proposed", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

/** The guideline sections a site can show (agents.contracts.ProfileSection). */
export const SECTION_LABEL: Record<string, string> = {
  positioning: "Positioning",
  personality: "Personality",
  values: "Values",
  tone_of_voice: "Tone of voice",
  approved_terminology: "Approved terminology",
  calls_to_action: "Calls to action",
  competitor_differentiation: "Competitor differentiation",
  content_examples: "Content examples",
};

export const sectionLabel = (section: string): string => SECTION_LABEL[section] ?? section.replaceAll("_", " ");

/** Reads and requests still running: the page refreshes while there are any. */
export function working(reads: readonly SiteRead[], drafts: readonly ProfileDraft[]): boolean {
  return (
    reads.some((r) => r.status === "requested" || r.status === "reading") ||
    drafts.some((d) => d.status === "requested" || d.status === "drafting")
  );
}

/** "5 pages read · 1 refused · 2 waiting", leaving out counts of zero. */
export function pagesLine(pages: SiteRead["pages"]): string {
  const read = pages.captured;
  const parts = [`${read} page${read === 1 ? "" : "s"} read`];
  if (pages.refused) parts.push(`${pages.refused} refused`);
  if (pages.failed) parts.push(`${pages.failed} failed`);
  if (pages.requested) parts.push(`${pages.requested} waiting`);
  return parts.join(" · ");
}

/** Finished reads with at least one page: the ones proposals can be asked for. */
export function readsWithPages(reads: readonly SiteRead[]): SiteRead[] {
  return reads.filter((r) => r.status === "read" && r.pages.captured > 0);
}

/** Why a read failed, in the words used for a single capture. */
export function readReason(read: Pick<SiteRead, "reason" | "detail">): string {
  if (!read.reason) return "The site could not be read.";
  return captureReason(read.reason, read.detail).replace("The page could not be captured.", "The site could not be read.");
}

export const CONFIDENCE_LABEL: Record<NonNullable<ProfileDraft["confidence"]>, string> = {
  low: "Low confidence",
  medium: "Medium confidence",
  high: "High confidence",
};
