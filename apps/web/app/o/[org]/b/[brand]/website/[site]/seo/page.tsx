import { Badge, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { day } from "@/lib/research";
import { OPEN, proposalSummary, SEO_STATUS, STRATEGIST } from "@/lib/seo";
import { can, rightsIn } from "@/lib/roles";

import { askSeo } from "../../actions";

/**
 * Search suggestions (SEO proposals) for one site: the requests, newest first, and asking
 * for new ones. The SEO strategist suggests titles and descriptions from the health check,
 * Google search data and page speed; a person accepts each into a site change draft.
 */
export default async function SeoProposals({ params }: { params: Promise<{ org: string; brand: string; site: string }> }) {
  const { org, brand, site: siteId } = await params;
  const timeZone = await brandTimeZone(org, brand);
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
  const rights = rightsIn(me, org);
  const ready = strategist.current_version !== null;
  const canAsk = can(rights, "creative.write") && site.status === "active" && site.mode === "cms";
  const working = asked.some((s) => OPEN.includes(s.status));

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={siteHref} className="text-accent hover:underline">
          Back to {site.name}
        </Link>
      </p>
      <PageHeader
        title="Search suggestions"
        description="Better titles and descriptions for Google, suggested from your site's health check, search data and page speed. Nothing changes until a person accepts one, and it is then reviewed and published like any other change."
      />
      {working ? <PollRefresh seconds={5} /> : null}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <section aria-labelledby="requests" className="flex min-w-0 flex-col gap-3">
          <h2 id="requests" className="font-medium">
            Requests
          </h2>
          {asked.length === 0 ? (
            <EmptyState title="No suggestions yet">Your requests and the AI strategist&rsquo;s suggestions appear here, newest first.</EmptyState>
          ) : (
            <ul className="flex flex-col gap-3">
              {asked.map((s) => (
                <li key={s.id}>
                  <Card className="flex flex-col gap-1" data-testid="seo-request">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link href={`${returnTo}/${s.id}`} className="font-medium text-accent hover:underline">
                        Asked {day(s.created_at, timeZone)}
                      </Link>
                      <Badge tone={SEO_STATUS[s.status].tone}>{SEO_STATUS[s.status].label}</Badge>
                      {s.data_realm !== "live" ? <Badge tone="warning">{s.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
                    </div>
                    <p className="text-[0.8125rem] text-fg-muted">{proposalSummary(s)}</p>
                    {s.reason ? <p className="text-[0.8125rem]">{s.reason}</p> : null}
                  </Card>
                </li>
              ))}
            </ul>
          )}
        </section>

        <Card role="region" aria-labelledby="ask" className="self-start">
          <h2 id="ask" className="mb-3 font-medium">
            Ask for suggestions
          </h2>
          {!ready ? (
            <InlineAlert title="The SEO strategist is not active yet">
              It needs to pass its tests on a real AI model before it can suggest changes. Until then, change pages from the
              site&rsquo;s page by hand.{" "}
              <Link href={`${base}/workforce/${STRATEGIST}`} className="text-accent hover:underline">
                See the SEO strategist
              </Link>
            </InlineAlert>
          ) : site.mode !== "cms" ? (
            <InlineAlert title="This site has no website editor connected">A person changes its pages, so there is nothing to suggest here.</InlineAlert>
          ) : !canAsk ? (
            <p className="text-[0.8125rem] text-fg-muted">Your Super Admin, admins and marketers ask for suggestions.</p>
          ) : (
            <ActionForm action={askSeo.bind(null, org, brand, siteId)} submitLabel="Ask the SEO strategist">
              <p className="text-[0.8125rem] text-fg-muted">
                It looks at up to 10 pages: first those the health check found title or description problems on, then
                those with Google search data. Read the site or connect Google Search Console first, so there is evidence.
              </p>
            </ActionForm>
          )}
        </Card>
      </div>
    </>
  );
}
