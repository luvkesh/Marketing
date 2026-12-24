import { Badge, Card, Field, InlineAlert, PageHeader, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { day } from "@/lib/research";
import { AGENT_LABEL, KEYWORD_ANALYST, proposalSummary, QUESTION_STATUS } from "@/lib/research-questions";
import { brandedLabel, formatCount, sourceTitle, totalsLine } from "@/lib/search-queries";

import { askKeywordAnalyst, citeReport } from "../actions";

export default async function SearchQueryReport({
  params,
}: {
  params: Promise<{ org: string; brand: string; report: string }>;
}) {
  const { org, brand, report } = await params;
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/research/search-queries/${report}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  // The day the report was made, on the brand's own clock.
  const zone = await brandTimeZone(org, brand);
  const [r, cited, analyst, questions] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/search-query-reports/{report_id}", {
        params: { path: { ...path, report_id: report } },
      })
      .then((res) => data(res, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources", {
        params: { path, query: { kind: "search_query_report", limit: 200 } },
      })
      .then((res) => data(res, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/agents/{agent_id}", {
        params: { path: { ...path, agent_id: KEYWORD_ANALYST }, query: { days: 1, limit: 1 } },
      })
      .then((res) => data(res, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/questions", { params: { path, query: { limit: 100 } } })
      .then((res) => data(res, returnTo)),
  ]);
  const source = cited.find((s) => s.search_query_report_id === r.id);
  const asked = source ? questions.filter((q) => q.source_ids.includes(source.id)) : [];
  const active = analyst.current_version !== null;
  const t = r.totals;

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/research/search-queries`} className="text-accent hover:underline">
          All search query reports
        </Link>
      </p>
      <PageHeader
        title={sourceTitle(r)}
        description={`Made ${day(r.computed_at, zone)} from ${r.days_with_data} day${r.days_with_data === 1 ? "" : "s"} of Google search data. The app adds the numbers up itself; no AI works them out.`}
      />
      <div className="mb-4 flex flex-wrap gap-2">
        {r.provisional ? <Badge tone="warning">Not final yet</Badge> : <Badge tone="success">Final</Badge>}
        {r.data_realm !== "live" ? <Badge tone="warning">{r.data_realm === "demo" ? "Demo data" : "Test data"}</Badge> : null}
        {source ? <Badge tone="info">Cited in research</Badge> : null}
      </div>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-w-0 flex-col gap-4">
          <Card role="region" aria-labelledby="totals">
            <h2 id="totals" className="mb-2 font-medium">
              Totals
            </h2>
            <dl className="grid gap-2 text-[13px] sm:grid-cols-[10rem_1fr]">
              <dt className="text-fg-muted">All listed searches</dt>
              <dd>{totalsLine(t.all)}</dd>
              <dt className="text-fg-muted">Searches for your name</dt>
              <dd>{totalsLine(t.branded)}</dd>
              <dt className="text-fg-muted">Other searches</dt>
              <dd>{totalsLine(t.non_branded)}</dd>
              <dt className="text-fg-muted">Names used</dt>
              <dd>{r.terms.length > 0 ? r.terms.join(", ") : "None"}</dd>
            </dl>
            {r.notes.length > 0 ? (
              <ul className="mt-3 list-disc pl-5 text-[13px] text-fg-muted">
                {r.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            ) : null}
          </Card>

          <Card className="overflow-x-auto p-0">
            <table className="w-full text-[13px]">
              <caption className="px-4 py-2 text-left font-medium">
                Top {r.rows.length} search{r.rows.length === 1 ? "" : "es"} by clicks
              </caption>
              <thead className="text-left text-fg-muted">
                <tr>
                  <th className="px-4 py-2 font-medium">Search</th>
                  <th className="px-4 py-2 text-right font-medium">
                    <GlossaryTerm id="clicks" />
                  </th>
                  <th className="px-4 py-2 text-right font-medium">
                    <GlossaryTerm id="impressions" />
                  </th>
                  <th className="px-4 py-2 text-right font-medium">
                    <GlossaryTerm id="ctr" />
                  </th>
                  <th className="px-4 py-2 text-right font-medium">
                    <GlossaryTerm id="position" />
                  </th>
                  <th className="px-4 py-2 text-right font-medium">Days</th>
                  <th className="px-4 py-2 font-medium">Your name?</th>
                </tr>
              </thead>
              <tbody>
                {r.rows.map((q) => (
                  <tr key={q.query} className="border-t border-border">
                    <td className="px-4 py-2">{q.query}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{formatCount(q.clicks)}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{formatCount(q.impressions)}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{q.ctr === null ? "Unavailable" : `${q.ctr}%`}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{q.position ?? "Unavailable"}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{q.days}</td>
                    <td className="px-4 py-2">{brandedLabel(q.branded)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>

        <div className="flex flex-col gap-6">
          <Card role="region" aria-labelledby="analyse">
            <h2 id="analyse" className="mb-2 font-medium">
              Ask the AI keyword analyst
            </h2>
            {!source ? (
              <>
                <p className="mb-3 text-[13px]">
                  Cite the report in research first. The analyst then groups these queries into topics and proposes findings
                  that a person accepts or rejects; the numbers in each finding come from this report, not from the model.
                </p>
                <ActionForm action={citeReport.bind(null, org, brand, r.id)} submitLabel="Use in research" />
              </>
            ) : !active ? (
              <InlineAlert tone="info" title="The AI keyword analyst is not active yet">
                It is switched on once it passes its evaluations with a real model. The report is cited in research as
                &ldquo;{source.title}&rdquo;, so people can already use it in findings.
              </InlineAlert>
            ) : (
              <ActionForm action={askKeywordAnalyst.bind(null, org, brand, source.id)} submitLabel="Ask the AI keyword analyst">
                <Field id="question" label="Question" hint="For example: which topics do people search for that we have no content on?">
                  <Textarea id="question" name="question" rows={3} minLength={3} maxLength={500} required />
                </Field>
              </ActionForm>
            )}
          </Card>

          {asked.length > 0 ? (
            <Card role="region" aria-labelledby="asked">
              <h2 id="asked" className="mb-2 font-medium">
                Questions about this report
              </h2>
              <ul className="flex flex-col gap-2 text-[13px]">
                {asked.map((q) => (
                  <li key={q.id}>
                    <Link href={`${base}/research/questions/${q.id}`} className="text-accent hover:underline">
                      {q.question}
                    </Link>
                    <span className="text-fg-muted">
                      {" "}
                      · {AGENT_LABEL[q.agent_key]} · {QUESTION_STATUS[q.status].label} · {proposalSummary(q)}
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
        </div>
      </div>
    </>
  );
}
