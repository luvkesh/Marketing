import { Badge, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { day } from "@/lib/research";
import { OPEN, proposalSummary, SEO_STATUS, STRATEGIST } from "@/lib/seo";
import { WRITER_ROLES } from "@/lib/sites";

import { askSeo } from "../../actions";

/**
 * SEO proposals for one site: the requests, newest first, and asking for new ones. The SEO
 * strategist proposes titles and descriptions from the audit, Search Console and Core Web
 * Vitals; a person accepts each into a site change draft.
 */
export default async function SeoProposals({ params }: { params: Promise<{ org: string; brand: string; site: string }> }) {
  const { org, brand, site: siteId } = await params;
  const base = `/o/${org}/b/${brand}`;
  const siteHref = `${base}/website/${siteId}`;
  const returnTo = `${siteHref}/seo`;
  const path = { org_id: org, brand_id: brand, site_id: siteId };
  const client = await api(returnTo);
  const [me, site, asked, strategist] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/seo-suggestions", { params: { path } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}", {
        params: { path: { org_id: org, brand_id: brand, agent_id: STRATEGIST }, query: { days: 1, limit: 1 } },
      })
      .then((r) => data(r, returnTo)),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const ready = strategist.current_version !== null;
  const canAsk = WRITER_ROLES.includes(role) && site.status === "active" && site.mode === "cms";
  const working = asked.some((s) => OPEN.includes(s.status));

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={siteHref} className="text-accent hover:underline">
          Back to {site.name}
        </Link>
      </p>
      <PageHeader
        title="SEO proposals"
        description="The SEO strategist reads what the technical audit, Search Console and Core Web Vitals say about the site's pages and proposes new titles and descriptions. Nothing changes on the site: a proposal a person accepts becomes a site change draft, checked, reviewed and published like any other."
      />
      {working ? <PollRefresh seconds={5} /> : null}
      <div className="grid gap-6 xl:grid-cols-[1fr_24rem]">
        <section aria-labelledby="requests" className="flex min-w-0 flex-col gap-3">
          <h2 id="requests" className="font-medium">
            Requests
          </h2>
          {asked.length === 0 ? (
            <EmptyState title="No proposals yet">Requests and the strategist&rsquo;s proposals appear here, newest first.</EmptyState>
          ) : (
            <ul className="flex flex-col gap-3">
              {asked.map((s) => (
                <li key={s.id}>
                  <Card className="flex flex-col gap-1" data-testid="seo-request">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link href={`${returnTo}/${s.id}`} className="font-medium text-accent hover:underline">
                        Asked {day(s.created_at)}
                      </Link>
                      <Badge tone={SEO_STATUS[s.status].tone}>{SEO_STATUS[s.status].label}</Badge>
                      {s.data_realm !== "live" ? <Badge tone="warning">{s.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
                    </div>
                    <p className="text-[13px] text-fg-muted">{proposalSummary(s)}</p>
                    {s.reason ? <p className="text-[13px]">{s.reason}</p> : null}
                  </Card>
                </li>
              ))}
            </ul>
          )}
        </section>

        <Card role="region" aria-labelledby="ask" className="self-start">
          <h2 id="ask" className="mb-3 font-medium">
            Ask for proposals
          </h2>
          {!ready ? (
            <InlineAlert title="The SEO strategist is not active yet">
              It needs a passing evaluation on a real model before it can propose changes. Until then, change pages from the
              site&rsquo;s page by hand.{" "}
              <Link href={`${base}/workforce/${STRATEGIST}`} className="text-accent hover:underline">
                See the SEO strategist
              </Link>
            </InlineAlert>
          ) : site.mode !== "cms" ? (
            <InlineAlert title="This site has no CMS account">A person changes its pages, so there is nothing to propose here.</InlineAlert>
          ) : !canAsk ? (
            <p className="text-[13px] text-fg-muted">Owners, admins and marketers ask for proposals.</p>
          ) : (
            <ActionForm action={askSeo.bind(null, org, brand, siteId)} submitLabel="Ask the SEO strategist">
              <p className="text-[13px] text-fg-muted">
                It looks at up to 10 pages: first those the audit found title or description issues on, then those Search
                Console reads. Read the site or link a Search Console account first, so there is evidence.
              </p>
            </ActionForm>
          )}
        </Card>
      </div>
    </>
  );
}
