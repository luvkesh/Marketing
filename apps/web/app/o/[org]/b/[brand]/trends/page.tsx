import { Badge, Card, EmptyState, Field, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { datesText } from "@/lib/festivals";
import { RELEVANCE, TREND_KIND, count, stageOf } from "@/lib/trend-pages";

import { goOn, makeOpportunity, makePage } from "./actions";

/**
 * Trends (backlog 6.9.5): the brand's rising searches with what they rest on, the pages
 * made from them, where each page is and how it is doing.
 */
export default async function Trends({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const brandBase = `/o/${org}/b/${brand}`;
  const client = await api(`${brandBase}/trends`);
  const path = { org_id: org, brand_id: brand };
  // One round of reads at once: none depends on another.
  const [trends, pages, opportunities, sites, objectives] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/trends", { params: { path, query: { limit: 100 } } })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/trend-pages", { params: { path } }).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities", {
        params: { path, query: { status: "all", limit: 200 } },
      })
      .then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } }).then((r) => data(r)),
  ]);
  const byTrend = new Map(
    opportunities
      .filter((o) => o.kind === "trend")
      .map((o) => [o.trend_signal_id, o]),
  );
  const paged = new Set(pages.map((p) => p.opportunity_id));
  const activeSites = sites.filter((s) => s.status === "active");
  const goals = objectives.filter((o) => o.status === "active");
  return (
    <>
      <PageHeader
        title="Trends"
        description="Searches rising on your site, the pages made from them, and how each is doing, from your own Search Console data. A page goes live only after its checks and approvals."
      />
      <p className="mb-4 text-[0.8125rem]">
        <BackLink
          className="text-accent hover:underline"
          href={`${brandBase}/studio`}
        >
          Studio
        </BackLink>
      </p>

      <section aria-label="Pages made from trends" className="mb-8">
        <h2 className="mb-2 font-medium">Pages made from trends</h2>
        <Card className="overflow-x-auto p-0">
          {pages.length === 0 ? (
            <div className="p-5">
              <EmptyState title="No pages yet">
                Turn a trend into an idea, then plan a page for it below.
              </EmptyState>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                <tr>
                  <th className="px-4 py-2 font-medium">Search</th>
                  <th className="px-4 py-2 font-medium">Where it is</th>
                  <th className="px-4 py-2 font-medium">What happens next</th>
                  <th className="px-4 py-2 font-medium">Page</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {pages.map((p) => {
                  const stage = stageOf(p.stage);
                  return (
                    <tr key={p.id} data-testid="trend-page">
                      <td className="px-4 py-2">
                        <span className="font-medium">{p.topic}</span>
                        {p.data_realm === "demo" ? (
                          <>
                            {" "}
                            <Badge tone="warning">demo</Badge>
                          </>
                        ) : null}
                        {p.brief_id ? (
                          <Link
                            className="block text-[0.75rem] text-accent hover:underline"
                            href={`${brandBase}/studio/briefs/${p.brief_id}`}
                          >
                            Brief
                          </Link>
                        ) : null}
                      </td>
                      <td className="px-4 py-2">
                        <Badge tone={stage.tone}>{stage.label}</Badge>
                      </td>
                      <td className="px-4 py-2 text-[0.8125rem]">
                        {p.next_step ? (
                          <ActionForm
                            action={goOn.bind(
                              null,
                              org,
                              brand,
                              p.opportunity_id,
                            )}
                            submitLabel={`Go on: ${p.next_step}`}
                            variant="secondary"
                            pendingLabel="Working…"
                            className="flex"
                          />
                        ) : (
                          <span data-testid="waiting">{p.waiting}</span>
                        )}
                      </td>
                      <td className="px-4 py-2 text-[0.8125rem]">
                        {p.site_change_id && p.path ? (
                          <Link
                            className="text-accent hover:underline"
                            href={`${brandBase}/website/${p.site_id}/changes/${p.site_change_id}`}
                          >
                            {p.path}
                          </Link>
                        ) : (
                          <span className="text-fg-muted">Not drafted yet</span>
                        )}
                        {p.url ? (
                          <a
                            className="block text-accent hover:underline"
                            href={p.url}
                            target="_blank"
                            rel="noreferrer"
                          >
                            Open the live page
                          </a>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>
      </section>

      <section aria-label="Trending searches">
        <h2 className="mb-2 font-medium">Trending searches</h2>
        {trends.length === 0 ? (
          <Card>
            <EmptyState title="No trends found yet">
              Trends are found after each Search Console sync, from the newest
              two whole weeks of your site&apos;s searches.
            </EmptyState>
          </Card>
        ) : (
          <div className="flex flex-col gap-3">
            {trends.map((t) => {
              const opportunity = byTrend.get(t.id);
              return (
                <Card key={t.id} data-testid="trend">
                  <div className="flex flex-wrap items-baseline gap-2">
                    <h3 className="font-medium">{t.term}</h3>
                    <Badge tone="info">{TREND_KIND[t.kind] ?? t.kind}</Badge>
                    {t.status === "dismissed" ? (
                      <Badge tone="neutral">dismissed</Badge>
                    ) : null}
                    {t.provisional ? (
                      <Badge tone="warning">numbers may still change</Badge>
                    ) : null}
                  </div>
                  <p className="mt-1 text-[0.8125rem]">{t.evidence}</p>
                  <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 text-[0.8125rem] sm:grid-cols-4">
                    <div>
                      <dt className="text-fg-muted">
                        Impressions, {datesText(t.current_start, t.current_end)}
                      </dt>
                      <dd className="tabular-nums">{count(t.current_value)}</dd>
                    </div>
                    <div>
                      <dt className="text-fg-muted">The week before</dt>
                      <dd className="tabular-nums">
                        {count(t.previous_value)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-fg-muted">Clicks</dt>
                      <dd className="tabular-nums">{count(t.clicks)}</dd>
                    </div>
                    <div>
                      <dt className="text-fg-muted">Average position</dt>
                      <dd className="tabular-nums">
                        {t.position ?? "unknown"}
                      </dd>
                    </div>
                  </dl>
                  <div className="mt-3 text-[0.8125rem]">
                    {t.status === "new" ? (
                      <ActionForm
                        action={makeOpportunity.bind(null, org, brand, t.id)}
                        submitLabel="Make it an idea"
                        className="flex flex-wrap items-end gap-3"
                      >
                        <Field
                          id={`relevance-${t.id}`}
                          label="How relevant is it to the brand?"
                        >
                          <Select
                            id={`relevance-${t.id}`}
                            name="relevance"
                            defaultValue="0.6"
                          >
                            {RELEVANCE.map((r) => (
                              <option key={r.value} value={r.value}>
                                {r.label}
                              </option>
                            ))}
                          </Select>
                        </Field>
                      </ActionForm>
                    ) : opportunity &&
                      !paged.has(opportunity.id) &&
                      opportunity.status !== "rejected" ? (
                      activeSites.length === 0 ? (
                        <p className="text-fg-muted">
                          Add a site to make a page for it.{" "}
                          <Link
                            className="text-accent hover:underline"
                            href={`${brandBase}/website`}
                          >
                            Website
                          </Link>
                        </p>
                      ) : (
                        <ActionForm
                          action={makePage.bind(
                            null,
                            org,
                            brand,
                            opportunity.id,
                          )}
                          submitLabel="Make a page"
                          className="flex flex-wrap items-end gap-3"
                        >
                          <Field id={`site-${t.id}`} label="Site">
                            <Select
                              id={`site-${t.id}`}
                              name="site_id"
                              defaultValue={activeSites[0]!.id}
                            >
                              {activeSites.map((s) => (
                                <option key={s.id} value={s.id}>
                                  {s.name} ({s.domain})
                                </option>
                              ))}
                            </Select>
                          </Field>
                          <Field id={`objective-${t.id}`} label="Goal">
                            <Select
                              id={`objective-${t.id}`}
                              name="objective_id"
                              defaultValue={goals[0]?.id ?? ""}
                            >
                              {goals.map((g) => (
                                <option key={g.id} value={g.id}>
                                  {g.name}
                                </option>
                              ))}
                            </Select>
                          </Field>
                        </ActionForm>
                      )
                    ) : opportunity && paged.has(opportunity.id) ? (
                      <p className="text-fg-muted">It has a page: see above.</p>
                    ) : null}
                  </div>
                </Card>
              );
            })}
          </div>
        )}
      </section>
    </>
  );
}
