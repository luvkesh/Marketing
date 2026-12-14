import { Badge, Card, EmptyState } from "@mos/ui";
import Link from "next/link";

import {
  type AuditIssue,
  SEVERITY,
  type SiteAudit as Audit,
  auditSummary,
  countBySeverity,
  draftPage,
  kindLabel,
} from "@/lib/audit";
import { inZone } from "@/lib/publishing";

interface CmsPage {
  ref: string;
  path: string;
  kind: string;
  protected: boolean;
}

/**
 * The site's technical audit (backlog 6.3.3): made from each read of the site in Research,
 * its open issues most severe first, and what the latest read found fixed. A fix is a site
 * change: an issue on a page the product may change links to drafting one.
 */
export function SiteAudit({
  org,
  brand,
  siteId,
  audits,
  open,
  fixed,
  pages,
  writable,
  canWrite,
  zone,
}: {
  org: string;
  brand: string;
  siteId: string;
  audits: Audit[];
  open: AuditIssue[];
  fixed: AuditIssue[];
  pages: CmsPage[];
  writable: Set<string>;
  canWrite: boolean;
  zone: string;
}) {
  const latest = audits[0];
  const research = `/o/${org}/b/${brand}/research/website`;
  const counts = countBySeverity(open);
  const recent = latest ? fixed.filter((i) => i.fixed_audit_id === latest.id) : [];
  return (
    <Card className="mb-4 flex flex-col gap-3" role="region" aria-labelledby="site-audit-title">
      <h2 id="site-audit-title" className="font-medium">
        Technical audit
      </h2>
      {!latest ? (
        <EmptyState title="No audit yet">
          An audit is made each time the site is read in{" "}
          <Link className="text-accent hover:underline" href={research}>
            Research
          </Link>
          : status codes, titles, descriptions, canonicals, noindex, broken links and sitemap coverage.
        </EmptyState>
      ) : (
        <>
          <p className="text-[13px]" data-testid="audit-summary">
            From the read of {inZone(latest.read_finished_at, zone)}: {auditSummary(latest)}{" "}
            {latest.sitemap_read ? "" : "No sitemap was read. "}
            <Link className="text-accent hover:underline" href={research}>
              Read the site again
            </Link>{" "}
            to check fixes.
          </p>
          {latest.truncated.length > 0 ? (
            <p className="text-[13px] text-fg-muted">
              Only the first 200 issues of a kind are kept ({latest.truncated.map(kindLabel).join(", ")}).
            </p>
          ) : null}
          {open.length === 0 ? (
            <p className="text-[13px]">No open issues.</p>
          ) : (
            <>
              <p className="text-[13px] text-fg-muted">
                {open.length} open: {counts.high} high, {counts.medium} medium, {counts.low} low. An issue closes when a
                later read checks its page and no longer finds it.
              </p>
              <table className="w-full text-left text-[13px]" aria-label="Open issues">
                <thead className="text-fg-muted">
                  <tr>
                    <th className="py-1 pr-3 font-normal">Severity</th>
                    <th className="py-1 pr-3 font-normal">Issue</th>
                    <th className="py-1 pr-3 font-normal">Page</th>
                    <th className="py-1 font-normal">What was found</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {open.map((issue) => {
                    const page = canWrite ? draftPage(issue, pages, writable) : null;
                    return (
                      <tr key={issue.id} data-testid="audit-issue">
                        <td className="py-2 pr-3 align-top">
                          <Badge tone={SEVERITY[issue.severity].tone}>{SEVERITY[issue.severity].label}</Badge>
                        </td>
                        <td className="py-2 pr-3 align-top">{kindLabel(issue.kind)}</td>
                        <td className="py-2 pr-3 align-top font-medium">{issue.path}</td>
                        <td className="py-2 align-top">
                          {issue.detail}
                          {page ? (
                            <>
                              {" "}
                              <Link
                                className="text-accent hover:underline"
                                href={`/o/${org}/b/${brand}/website/${siteId}/draft?ref=${encodeURIComponent(page.ref)}`}
                              >
                                Draft a change
                              </Link>
                            </>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </>
          )}
          {recent.length > 0 ? (
            <div className="flex flex-col gap-1 text-[13px]" data-testid="audit-fixed">
              <h3 className="font-medium">Fixed since the read before</h3>
              <ul className="flex flex-col gap-1">
                {recent.map((issue) => (
                  <li key={issue.id}>
                    <Badge tone="success">Fixed</Badge> {kindLabel(issue.kind)} on {issue.path}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      )}
    </Card>
  );
}
