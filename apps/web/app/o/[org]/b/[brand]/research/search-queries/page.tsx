import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { day } from "@/lib/research";
import { can, rightsIn } from "@/lib/roles";
import { defaultPeriod, formatCount, periodOf, totalsLine } from "@/lib/search-queries";

import { addTerm, makeReport, removeTerm } from "./actions";

export default async function SearchQueries({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const timeZone = await brandTimeZone(org, brand);
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/research/search-queries`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [terms, reports, sources, me] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/search-terms", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/search-query-reports", { params: { path, query: { limit: 50 } } })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/sources", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
  ]);
  // Anyone who reads results can make a report; the search terms are for data managers.
  const canManage = can(rightsIn(me, org), "data.manage");
  const consoles = sources.filter((s) => s.connector === "search_console");
  // The simulated Search Console brings page numbers only, never the searches people typed.
  const simulatedOnly = consoles.length === 0 && sources.some((s) => s.connector === "simulated_search_console");
  // A report reads one realm: offer only the realms a Google search account brings.
  const realms = ["live", "demo"].filter((r) => consoles.some((s) => (s.data_realm === "live" ? "live" : "demo") === r));
  const period = defaultPeriod(new Date());

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/research`} className="text-accent hover:underline">
          Back to research
        </Link>
      </p>
      <PageHeader
        title="Search queries"
        description="What people typed into Google before they found you. Use a report in research or hand it to the AI keyword analyst. Google doesn't list every search, so totals run lower than your site's own clicks."
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <section aria-labelledby="reports" className="flex min-w-0 flex-col gap-3">
          <h2 id="reports" className="font-medium">
            Reports
          </h2>
          {reports.length === 0 ? (
            <EmptyState title="No reports yet">
              {simulatedOnly
                ? "Your simulated Search Console brings page numbers only, not the searches people typed. Connect Google Search Console under Connected accounts for search queries."
                : consoles.length === 0
                ? "Connect Google Search Console under Connected accounts. Its searches arrive with each sync."
                : "Make a report for a period to see the brand's search queries."}
            </EmptyState>
          ) : (
            <Card className="overflow-x-auto p-0">
              <table className="w-full text-[0.8125rem]">
                <caption className="sr-only">Search query reports, newest first</caption>
                <thead className="text-left text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">Period</th>
                    <th className="px-4 py-2 font-medium">All listed searches</th>
                    <th className="px-4 py-2 font-medium">Clicks from searches for your name</th>
                    <th className="px-4 py-2 font-medium">Made</th>
                  </tr>
                </thead>
                <tbody>
                  {reports.map((r) => (
                    <tr key={r.id} className="border-t border-border">
                      <td className="px-4 py-2">
                        <span className="flex flex-wrap items-center gap-2">
                          <Link href={`${returnTo}/${r.id}`} className="text-accent hover:underline">
                            {periodOf(r)}
                          </Link>
                          {r.provisional ? <Badge tone="warning">Not final yet</Badge> : null}
                          {r.data_realm !== "live" ? <Badge tone="warning">Demo data</Badge> : null}
                        </span>
                      </td>
                      <td className="px-4 py-2">{totalsLine(r.totals.all)}</td>
                      <td className="px-4 py-2">{r.totals.branded ? formatCount(r.totals.branded.clicks) : "Unavailable"}</td>
                      <td className="px-4 py-2 text-fg-muted">{day(r.computed_at, timeZone)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}
        </section>

        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="make">
            <h2 id="make" className="mb-3 font-medium">
              Make a report
            </h2>
            {consoles.length === 0 ? (
              <EmptyState title={simulatedOnly ? "Search queries need Google Search Console" : "Connect Google Search Console first"}>
                {simulatedOnly
                  ? "The simulated Search Console you connected brings page numbers only, not search queries. "
                  : "A report reads the searches Google Search Console sends. "}
                <Link href={`${base}/integrations`} className="text-accent hover:underline">
                  Connected accounts
                </Link>
              </EmptyState>
            ) : (
            <ActionForm action={makeReport.bind(null, org, brand)} submitLabel="Make the report">
              <div className="grid grid-cols-2 gap-3">
                <Field id="period_start" label="From">
                  <Input id="period_start" name="period_start" type="date" defaultValue={period.start} required />
                </Field>
                <Field id="period_end" label="To">
                  <Input id="period_end" name="period_end" type="date" defaultValue={period.end} required />
                </Field>
              </div>
              {realms.length > 1 ? (
                <Field id="realm" label="Data" hint="Demo data is never combined with live data.">
                  <Select id="realm" name="realm" defaultValue="live">
                    <option value="live">Live</option>
                    <option value="demo">Demo</option>
                  </Select>
                </Field>
              ) : (
                <input type="hidden" name="realm" value={realms[0] ?? "live"} />
              )}
              {consoles.length > 1 ? (
                <Field id="data_source_id" label="Google account" hint="Pick one when two connected Google accounts report the same searches.">
                  <Select id="data_source_id" name="data_source_id" defaultValue="">
                    <option value="">All accounts</option>
                    {consoles.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.account_ref ?? s.name}
                      </option>
                    ))}
                  </Select>
                </Field>
              ) : null}
            </ActionForm>
            )}
          </Card>

          <Card role="region" aria-labelledby="terms">
            <h2 id="terms" className="mb-1 font-medium">
              Search terms
            </h2>
            <p className="mb-3 text-[0.8125rem] text-fg-muted">
              A query that contains one of these, as whole words and in any case, counts as branded: &ldquo;skyline&rdquo; matches
              &ldquo;Skyline hotels&rdquo; but not &ldquo;skylines&rdquo;. Reports keep the terms they used.
            </p>
            {terms.length === 0 ? (
              <p className="mb-3 text-[0.8125rem]">No names added yet, so reports cannot tell searches for your name from other searches.</p>
            ) : (
              <ul aria-label="Search terms" className="mb-3 flex flex-col gap-2">
                {terms.map((t) => (
                  <li key={t.id} className="flex items-center justify-between gap-2 text-[0.8125rem]">
                    <span>{t.term}</span>
                    {canManage ? (
                      <ActionForm action={removeTerm.bind(null, org, brand, t.id)} submitLabel={`Remove ${t.term}`} variant="secondary" />
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            {canManage ? (
              <ActionForm action={addTerm.bind(null, org, brand)} submitLabel="Add name" resetOnSuccess>
                <Field id="term" label="Your name as people search it" hint="The brand's name, a product or a common misspelling.">
                  <Input id="term" name="term" minLength={2} maxLength={100} required />
                </Field>
              </ActionForm>
            ) : null}
          </Card>
        </div>
      </div>
    </>
  );
}
