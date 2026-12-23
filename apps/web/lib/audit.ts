/**
 * A site's technical audit (backlog 6.3.3): what each kind of issue means, how much it
 * matters, and which of the CMS's pages an issue is on, so its fix can be drafted as a
 * site change.
 */
import type { Tone } from "@mos/ui";
import type { Schemas } from "@mos/api-client";

export type SiteAudit = Schemas["SiteAuditOut"];
export type AuditIssue = Schemas["SiteAuditIssueOut"];
export type Severity = AuditIssue["severity"];

export const SEVERITY: Record<Severity, { label: string; tone: Tone }> = {
  high: { label: "High", tone: "danger" },
  medium: { label: "Medium", tone: "warning" },
  low: { label: "Low", tone: "neutral" },
};

export const KIND_LABEL: Record<string, string> = {
  http_error: "Page answers an error",
  unreachable: "Page could not be read",
  redirect: "List of pages (sitemap) has a redirect",
  noindex: "Kept out of Google (noindex)",
  missing_title: "No title",
  duplicate_title: "Same title as other pages",
  missing_description: "No search result description (meta description)",
  duplicate_description: "Same search result description as other pages",
  missing_canonical: "No main address (canonical)",
  multiple_canonicals: "Several main addresses (canonical)",
  canonical_off_site: "Main address (canonical) on another site",
  canonical_broken: "Main address (canonical) answers an error",
  broken_link: "Broken link",
  no_sitemap: "No list of pages (sitemap)",
  not_in_sitemap: "Page missing from the list of pages (sitemap)",
};

/** Issues a page change can fix (the others are fixed in the CMS's settings or server). */
const FIXED_IN_A_PAGE = new Set([
  "missing_title",
  "duplicate_title",
  "missing_description",
  "duplicate_description",
  "missing_canonical",
  "multiple_canonicals",
  "canonical_off_site",
  "canonical_broken",
  "broken_link",
]);

export function kindLabel(kind: string): string {
  return KIND_LABEL[kind] ?? kind.replaceAll("_", " ");
}

/** A path as the CMS and the read may each write it: no trailing slash but the root's. */
export function samePath(path: string): string {
  const trimmed = path.length > 1 ? path.replace(/\/+$/, "") : path;
  return trimmed.toLowerCase() || "/";
}

interface CmsPage {
  ref: string;
  path: string;
  kind: string;
  protected: boolean;
}

/** The CMS page an issue's fix is drafted on, when the product may change it. */
export function draftPage(issue: AuditIssue, pages: CmsPage[], writable: Set<string>): CmsPage | null {
  if (!FIXED_IN_A_PAGE.has(issue.kind)) return null;
  const want = samePath(issue.path);
  const page = pages.find((p) => samePath(p.path) === want);
  return page && !page.protected && writable.has(page.kind) ? page : null;
}

/** One line on an audit. The first one has no read before it, so it compares with nothing. */
export function auditSummary(audit: SiteAudit, first = false): string {
  const pages = audit.pages_audited === 1 ? "1 page checked" : `${audit.pages_audited} pages checked`;
  const unread = audit.pages_unread ? `, ${audit.pages_unread} not checked` : "";
  const issues = audit.found === 1 ? "1 issue" : `${audit.found} issues`;
  if (first) return `${pages}${unread}; ${issues}.`;
  return `${pages}${unread}; ${issues} (${audit.opened} new, ${audit.fixed} fixed since the read before).`;
}

export function countBySeverity(issues: AuditIssue[]): Record<Severity, number> {
  const counts: Record<Severity, number> = { high: 0, medium: 0, low: 0 };
  for (const issue of issues) counts[issue.severity] += 1;
  return counts;
}
