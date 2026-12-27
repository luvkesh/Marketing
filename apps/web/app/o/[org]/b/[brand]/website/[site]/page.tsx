import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { ConfirmAction } from "@/components/confirm-action";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { siteAddress } from "@/lib/site-address";
import { problemState } from "@/lib/form";
import { platformLabel } from "@/lib/integrations";
import { cannotRead } from "@/lib/page-numbers";
import { inZone } from "@/lib/publishing";
import { day } from "@/lib/research";
import { proposalSummary, SEO_STATUS } from "@/lib/seo";
import {
  CHANGE_STATUS,
  type SiteChange,
  changeKindLabel,
  pageKindLabel,
  zoneLines,
  zoneWhy,
} from "@/lib/sites";
import { can, rightsIn } from "@/lib/roles";

import { addZone, archiveSite, removeZone } from "../actions";
import { SiteAudit } from "./audit";
import { PageAccounts } from "./page-accounts";
import { Vitals } from "./vitals";

/**
 * One site: its pages (protected ones say why), its health check (technical audit), its
 * search suggestions (SEO proposals), page speed (Core Web Vitals) and page numbers, the
 * changes to its pages and its protected areas (zones). Each section leads with its state;
 * how it works waits behind a "How … works" disclosure.
 */
export default async function SitePage({ params }: { params: Promise<{ org: string; brand: string; site: string }> }) {
  const { org, brand, site: siteId } = await params;
  const timeZone = await brandTimeZone(org, brand);
  const base = `/o/${org}/b/${brand}/website`;
  const client = await api(`${base}/${siteId}`);
  const path = { org_id: org, brand_id: brand, site_id: siteId };
  const [brandRow, me, site, changes, vitals, connectors, pageAccounts, audits, openIssues, fixedIssues, seo, brandAccounts] = await Promise.all([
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
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path: { org_id: org, brand_id: brand } } }).then(data),
  ]);
  const vitalsPlatforms = connectors
    // Only services of the site's realm: a simulated one would show demo numbers as a real site's visitors.
    .filter((c) => c.web_vitals && c.connectable && c.simulated === (site.data_realm === "demo"))
    .map((c) => ({ platform: c.platform, label: platformLabel(c.platform) }));
  const pages =
    site.mode === "cms"
      ? await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/pages", { params: { path } })
      : null;
  const rights = rightsIn(me, org);
  const canWrite = can(rights, "creative.write") && site.status === "active" && site.mode === "cms";
  const canGovern = can(rights, "governance.manage");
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
            ? `${siteAddress(site.base_url)}, changed through ${site.cms?.name ?? "its website editor"}. ${site.cms?.verified_by ? `A change counts as done once the app ${site.cms.verified_by}.` : ""}`
            : `${siteAddress(site.base_url)}. This site has no website editor account connected: a person changes its pages.`
        }
      />
      <p className="mb-4 text-[0.8125rem]">
        <Link className="text-accent hover:underline" href={base}>
          All sites
        </Link>
        {site.data_realm === "demo" ? (
          <>
            {" "}
            · <Badge tone="warning">Demo data</Badge> Simulated website editor: nothing reaches a real website.
          </>
        ) : null}
      </p>

      {pages ? (
        <Card className="mb-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-medium">Pages</h2>
            {canWrite ? (
              <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/${siteId}/draft`}>
                Draft a new page
              </Link>
            ) : null}
          </div>
          {pages.error ? (
            <InlineAlert tone="danger" title={problemState(pages.error).error ?? "The website editor could not be read."} />
          ) : (
            <ul className="flex flex-col divide-y divide-border" data-testid="pages">
              {pages.data.map((p) => {
                const change = open.get(p.path);
                return (
                  <li key={p.ref} className="flex flex-col gap-1 py-2 text-[0.8125rem]" data-testid="site-page">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{p.path}</span>
                      <span>{p.title}</span>
                      <span className="text-fg-muted">{pageKindLabel(p.kind)}</span>
                      {p.status === "draft" ? <Badge tone="neutral">Draft in your website editor</Badge> : null}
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
                        Protected, never changed here: {zoneWhy(p.zone)} Change it in your website
                        editor itself.
                      </span>
                    ) : canWrite && writable.has(p.kind) ? (
                      <Link
                        className="text-accent hover:underline"
                        href={`${base}/${siteId}/draft?ref=${encodeURIComponent(p.ref)}`}
                      >
                        Change this page
                      </Link>
                    ) : !writable.has(p.kind) ? (
                      <span className="text-fg-muted">This app does not edit pages of this kind ({pageKindLabel(p.kind).toLowerCase()}) in this website editor.</span>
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
              <GlossaryTerm id="seo">Search suggestions</GlossaryTerm>
            </h2>
            <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/${siteId}/seo`}>
              See search suggestions
            </Link>
          </div>
          <p className="text-[0.8125rem] text-fg-muted" data-testid="seo-latest">
            {seo[0]
              ? `Latest: asked ${day(seo[0].created_at, timeZone)}, ${SEO_STATUS[seo[0].status].label.toLowerCase()}. ${proposalSummary(seo[0])}`
              : "The SEO strategist suggests page titles and descriptions for Google from the health check, Google search data and page speed; a person accepts each one into a change."}
          </p>
        </Card>
      ) : null}

      <Vitals
        org={org}
        brand={brand}
        siteId={siteId}
        found={vitals}
        platforms={vitalsPlatforms}
        rights={rights}
        zone={zone}
        active={site.status === "active"}
      />

      <PageAccounts
        org={org}
        brand={brand}
        siteId={siteId}
        found={pageAccounts}
        unreadable={cannotRead(pageAccounts, brandAccounts, connectors, site)}
        rights={rights}
        active={site.status === "active"}
      />

      <Card className="mb-4 flex flex-col gap-3">
        <h2 className="font-medium">Changes</h2>
        {changes.length === 0 ? (
          <EmptyState title="No changes yet">
            {site.mode === "cms"
              ? "A change is drafted from a page above."
              : "This site has no website editor account connected, so a person changes its pages on the site itself."}
          </EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-border" data-testid="changes">
            {changes.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-2 py-2 text-[0.8125rem]" data-testid="site-change">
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
        <h2 className="font-medium">Protected areas</h2>
        <p className="text-[0.8125rem] text-fg-muted">
          Pages here are never changed by this app, for the AI or for a person.
        </p>
        <Disclosure label="How protected areas work" openLabel="Hide how protected areas work">
          <p className="text-[0.8125rem] text-fg-muted">
            Checkout, cart, account and legal pages are always protected, and so are the areas your website editor marks.
            Those cannot be removed. You can add areas by path, and remove the ones you added, after confirming it&apos;s
            you.
          </p>
        </Disclosure>
        {(() => {
          // The brand's own areas are listed in full; the built-in ones (about 30) wait behind a
          // disclosure so a phone does not scroll past them to reach the form.
          const zoneRow = ({ key, text, reason, zone: z }: ReturnType<typeof zoneLines<(typeof site.zones)[number]>>[number]) => (
            <li key={key} className="flex flex-wrap items-center gap-2" data-testid="zone">
              <span className="min-w-0 font-medium wrap-anywhere">{text}</span>
              <span className="min-w-0 text-fg-muted">{reason}</span>
              {z?.id && canGovern ? (
                <ActionForm
                  action={removeZone.bind(null, org, brand, siteId, z.id)}
                  submitLabel="Remove"
                  variant="secondary"
                  className="flex items-center gap-2"
                />
              ) : null}
            </li>
          );
          const lines = zoneLines(site.zones);
          const own = lines.filter((l) => l.zone?.source === "brand");
          const fixed = lines.filter((l) => l.zone?.source !== "brand");
          return (
            <>
              {own.length > 0 ? <ul className="flex flex-col gap-1 text-[0.8125rem]">{own.map(zoneRow)}</ul> : null}
              {fixed.length > 0 ? (
                <Disclosure
                  label={`Show the ${fixed.length} ${fixed.length === 1 ? "area" : "areas"} that are always protected`}
                  openLabel="Hide the areas that are always protected"
                >
                  <ul className="flex flex-col gap-1 text-[0.8125rem]">{fixed.map(zoneRow)}</ul>
                </Disclosure>
              ) : null}
            </>
          );
        })()}
        {canGovern ? (
          <ActionForm
            action={addZone.bind(null, org, brand, siteId)}
            submitLabel="Add protected area"
            resetOnSuccess
            className="flex flex-col gap-3"
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="pattern" label="Path">
                <Input id="pattern" name="pattern" required maxLength={200} aria-describedby="pattern-example" />
              </Field>
              <Field id="reason" label="Why">
                <Input id="reason" name="reason" required maxLength={300} />
              </Field>
            </div>
            <p id="pattern-example" className="text-[0.75rem] text-fg-muted">
              For example /offers/** (everything under /offers) or **/careers.
            </p>
          </ActionForm>
        ) : null}
      </Card>

      {canGovern && site.status === "active" ? (
        <Card role="region" aria-labelledby="site-archive" className="mb-4 flex flex-col gap-2">
          <h2 id="site-archive" className="font-medium">
            Archive this site
          </h2>
          <p className="text-[0.8125rem] text-fg-muted">
            For a site added by mistake or no longer used. It stays listed as archived with its history, nothing is changed on
            the site itself, and its address can then be added again.
          </p>
          <div>
            <ConfirmAction
              action={archiveSite.bind(null, org, brand, siteId)}
              label="Archive this site"
              question="The site stops taking changes, health checks and page speed reads from this app. This cannot be undone here."
              confirmLabel="Yes, archive it"
              pendingLabel="Archiving…"
            />
          </div>
        </Card>
      ) : null}
    </>
  );
}
