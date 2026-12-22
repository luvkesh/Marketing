/**
 * SEO proposals (backlog 6.3.4): a person asks, the SEO strategist reads what the audit,
 * Search Console and Core Web Vitals say about the site's pages and proposes new titles and
 * descriptions, and each becomes a site change draft only when a person accepts it.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

export type SeoSuggestion = Schemas["SeoSuggestionOut"];
export type SeoProposal = Schemas["SeoProposalOut"];
export type SeoEvidence = Schemas["SeoEvidenceOut"];
export type SeoStatus = SeoSuggestion["status"];

/** The SEO strategist's id (its page is under AI workforce). */
export const STRATEGIST = "d7.seo_strategist";

export const SEO_STATUS: Record<SeoStatus, { label: string; tone: Tone }> = {
  requested: { label: "Asked", tone: "info" },
  analysing: { label: "Being written", tone: "info" },
  answered: { label: "Answered", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

/** Requests the agent is still working on: the page refreshes while there are any. */
export const OPEN: readonly SeoStatus[] = ["requested", "analysing"];

export const PROPOSAL_STATUS: Record<SeoProposal["status"], { label: string; tone: Tone }> = {
  pending: { label: "Waiting for a person", tone: "warning" },
  accepted: { label: "Drafted as a change", tone: "success" },
  rejected: { label: "Rejected", tone: "neutral" },
};

export const FIELD_LABEL: Record<string, string> = {
  title: "Title",
  meta_title: "Title in search results",
  meta_description: "Search result description",
  excerpt: "Excerpt",
};

export const EVIDENCE_LABEL: Record<SeoEvidence["kind"], string> = {
  audit_issue: "Health check",
  // A page's numbers from a linked account: Search Console or Analytics, named in the text.
  search: "Page numbers",
  query: "Google search",
  vitals: "Page speed",
};

export function fieldLabel(name: string): string {
  return FIELD_LABEL[name] ?? name;
}

/** Every piece of evidence the agent was given, by its ref. */
export function evidenceByRef(s: Pick<SeoSuggestion, "pages" | "site_evidence">): Map<string, SeoEvidence> {
  const found = new Map<string, SeoEvidence>();
  for (const e of s.site_evidence) found.set(e.ref, e);
  for (const p of s.pages) for (const e of p.evidence) found.set(e.ref, e);
  return found;
}

/** "3 suggestions, 1 waiting for a person", or why there are none. */
export function proposalSummary(s: Pick<SeoSuggestion, "status" | "proposals" | "pages">): string {
  const pages = `${s.pages.length} page${s.pages.length === 1 ? "" : "s"} looked at`;
  if (s.status !== "answered") return `${pages}.`;
  const total = s.proposals.length;
  if (total === 0) return `${pages}; no suggestions: nothing in the evidence called for a change.`;
  const waiting = s.proposals.filter((p) => p.status === "pending").length;
  const found = `${total} suggestion${total === 1 ? "" : "s"}`;
  return `${pages}; ${found}, ${waiting === 0 ? "all decided" : `${waiting} waiting for a person`}.`;
}

/** The text a field had, for the before side of a proposal: "(empty)" when it had none. */
export function before(value: string): string {
  return value.trim() ? value : "(empty)";
}
