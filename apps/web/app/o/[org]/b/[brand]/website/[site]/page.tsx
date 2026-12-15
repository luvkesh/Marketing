import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { problemState } from "@/lib/form";
import { platformLabel } from "@/lib/integrations";
import { inZone } from "@/lib/publishing";
import { day } from "@/lib/research";
import { proposalSummary, SEO_STATUS } from "@/lib/seo";
import {
  CHANGE_STATUS,
  type SiteChange,
  WRITER_ROLES,
  ZONE_ROLES,
  changeKindLabel,
  zoneText,
} from "@/lib/sites";

import { addZone, removeZone } from "../actions";
import { SiteAudit } from "./audit";
import { PageAccounts } from "./page-accounts";
import { Vitals } from "./vitals";

/**
 * One site: its pages (protected ones say why), its technical audit, its SEO proposals, Core
 * Web Vitals and page numbers, the changes to its pages and its protected zones.
 */
export default async function SitePage({ params }: { params: Promise<{ org: string; brand: string; site: string }> }) {
  const { org, brand, site: siteId } = await params;
  const base = `/o/${org}/b/${brand}/website`;
  const client = await api(`${base}/${siteId}`);
  const path = { org_id: org, brand_id: brand, site_id: siteId };
  const [brandRow, me, site, changes, vitals, connectors, pageAccounts, audits, openIssues, fixedIssues, seo] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path: { org_id: org, brand_id: brand } } }).then(data),
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/vitals", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/connectors", { params: { path: { org_id: org } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/page-accounts", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/audits", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/audit-issues", {
        params: { path, query: { status: "open" } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/audit-issues", {
        params: { path, query: { status: "fixed" } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/seo-suggestions", { params: { path } }).then(data),
  ]);
  const vitalsPlatforms = connectors
    .filter((c) => c.web_vitals && c.connectable)
    .map((c) => ({ platform: c.platform, label: platformLabel(c.platform) }));
  const pages =
    site.mode === "cms"
      ? await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/pages", { params: { path } })
      : null;
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canWrite = WRITER_ROLES.includes(role) && site.status === "active" && site.mode === "cms";
  const canGovern = ZONE_ROLES.includes(role);
  const writable = new Set(site.cms?.kinds ?? []);
  const zone = brandRow.timezone;
  // The newest change per page that is not settled, to show beside it.
  const open = new Map<string, SiteChange>();
  for (const c of changes) {
    if (["draft", "in_review", "approved", "queued", "awaiting_approval", "unknown"].includes(c.status) && !open.has(c.path)) {
      open.set(c.path, c);
    }
  }
  return (
    <>
      <PageHeader
        title={site.name}
        description={
          site.mode === "cms"
            ? `${site.base_url}, changed through ${site.cms?.name ?? "its CMS"}. ${site.cms?.verified_by ? `A change is verified when the product ${site.cms.verified_by}.` : ""}`
            : `${site.base_url}. This site has no CMS account: a person changes its pages.`
        }
      />
      <p className="mb-4 text-[13px]">
        <Link className="text-accent hover:underline" href={base}>
          All sites
        </Link>
        {site.data_realm === "demo" ? (
          <>
            {" "}
            · <Badge tone="warning">demo</Badge> Simulated CMS: nothing reaches a real website.
          </>
        ) : null}
      </p>

      {pages ? (
        <Card className="mb-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-medium">Pages</h2>
            {canWrite ? (
              <Link className="text-[13px] text-accent hover:underline" href={`${base}/${siteId}/draft`}>
                Draft a new page
              </Link>
            ) : null}
          </div>
          {pages.error ? (
            <InlineAlert tone="danger" title={problemState(pages.error).error ?? "The CMS could not be read."} />
          ) : (
            <ul className="flex flex-col divide-y divide-border" data-testid="pages">
              {pages.data.map((p) => {
                const change = open.get(p.path);
                return (
                  <li key={p.ref} className="flex flex-col gap-1 py-2 text-[13px]" data-testid="site-page">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{p.path}</span>
                      <span>{p.title}</span>
                      <span className="text-fg-muted">{p.kind}</span>
                      {p.status === "draft" ? <Badge tone="neutral">Draft in the CMS</Badge> : null}
                      {change ? (
                        <Link href={`${base}/${siteId}/changes/${change.id}`}>
                          <Badge tone={CHANGE_STATUS[change.status].tone}>
                            {`${changeKindLabel(change)}: ${CHANGE_STATUS[change.status].label}`}
                          </Badge>
                        </Link>
                      ) : null}
                    </div>
                    {p.protected && p.zone ? (
                      <span className="text-fg-muted" data-testid="protected-why">
                        Protected, never changed here: {p.zone.reason} ({zoneText(p.zone)}). Change it in the CMS itself.
                      </span>
                    ) : canWrite && writable.has(p.kind) ? (
                      <Link
                        className="text-accent hover:underline"
                        href={`${base}/${siteId}/draft?ref=${encodeURIComponent(p.ref)}`}
                      >
                        Change this page
                      </Link>
                    ) : !writable.has(p.kind) ? (
                      <span className="text-fg-muted">The product does not write {p.kind} pages on this CMS.</span>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
      ) : null}

      <SiteAudit
        org={org}
        brand={brand}
        siteId={siteId}
        audits={audits}
        open={openIssues}
        fixed={fixedIssues}
        pages={pages && !pages.error ? pages.data : []}
        writable={writable}
        canWrite={canWrite}
        zone={zone}
      />

      {site.mode === "cms" ? (
        <Card role="region" aria-labelledby="seo" className="mb-4 flex flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="seo" className="font-medium">
              SEO proposals
            </h2>
            <Link className="text-[13px] text-accent hover:underline" href={`${base}/${siteId}/seo`}>
              See SEO proposals
            </Link>
          </div>
          <p className="text-[13px] text-fg-muted" data-testid="seo-latest">
            {seo[0]
              ? `Latest: asked ${day(seo[0].created_at)}, ${SEO_STATUS[seo[0].status].label.toLowerCase()}. ${proposalSummary(seo[0])}`
              : "The SEO strategist proposes titles and descriptions from the audit, Search Console and Core Web Vitals; a person accepts each into a change."}
          </p>
        </Card>
      ) : null}

      <Vitals
        org={org}
        brand={brand}
        siteId={siteId}
        found={vitals}
        platforms={vitalsPlatforms}
        role={role}
        zone={zone}
        active={site.status === "active"}
      />

      <PageAccounts
        org={org}
        brand={brand}
        siteId={siteId}
        found={pageAccounts}
        role={role}
        active={site.status === "active"}
      />

      <Card className="mb-4 flex flex-col gap-3">
        <h2 className="font-medium">Changes</h2>
        {changes.length === 0 ? (
          <EmptyState title="No changes yet">A change is drafted from a page above.</EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-border" data-testid="changes">
            {changes.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-2 py-2 text-[13px]" data-testid="site-change">
                <Badge tone={CHANGE_STATUS[c.status].tone}>{CHANGE_STATUS[c.status].label}</Badge>
                <Link className="text-accent hover:underline" href={`${base}/${siteId}/changes/${c.id}`}>
                  {changeKindLabel(c)} of {c.path}
                </Link>
                <span className="text-fg-muted">{inZone(c.created_at, zone)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card className="flex flex-col gap-3" data-testid="zones">
        <h2 className="font-medium">Protected zones</h2>
        <p className="text-[13px] text-fg-muted">
          The product never changes a page in a zone, for an agent or a person. The defaults and the CMS&apos;s own cannot
          be removed; you can add zones, and remove the ones you added, after confirming it&apos;s you.
        </p>
        <ul className="flex flex-col gap-1 text-[13px]">
          {site.zones.map((z) => (
            <li key={`${z.source}-${z.kind}-${z.pattern}`} className="flex flex-wrap items-center gap-2" data-testid="zone">
              <span className="font-medium">{zoneText(z)}</span>
              <span className="text-fg-muted">{z.reason}</span>
              {z.id && canGovern ? (
                <ActionForm
                  action={removeZone.bind(null, org, brand, siteId, z.id)}
                  submitLabel="Remove"
                  variant="secondary"
                  className="flex items-center gap-2"
                />
              ) : null}
            </li>
          ))}
        </ul>
        {canGovern ? (
          <ActionForm
            action={addZone.bind(null, org, brand, siteId)}
            submitLabel="Add zone"
            resetOnSuccess
            className="flex flex-wrap items-end gap-3"
          >
            <Field id="pattern" label="Path" hint="For example /offers/** or **/careers.">
              <Input id="pattern" name="pattern" required maxLength={200} />
            </Field>
            <Field id="reason" label="Why">
              <Input id="reason" name="reason" required maxLength={300} />
            </Field>
          </ActionForm>
        ) : null}
      </Card>
    </>
  );
}
