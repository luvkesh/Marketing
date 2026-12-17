import { Badge, Card, Disclosure, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { GlossaryTerm } from "@/components/glossary-term";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { CLASSIFICATION_LABELS, type Classification, withDecimals } from "@/lib/metrics";
import { calendarDay, kpiLabel, periodLabel, reportCounts, when } from "@/lib/scheduled-tasks";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const label = (classification: string) => CLASSIFICATION_LABELS[classification as Classification] ?? classification;

export default async function SavedReport({ params }: { params: Promise<{ org: string; brand: string; report: string }> }) {
  const { org, brand, report: id } = await params;
  if (!UUID.test(id)) notFound();
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/reports/${id}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [report, kpis, tasks] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/results-reports/{report_id}", {
        params: { path: { ...path, report_id: id } },
      })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", { params: { path, query: { limit: 200 } } })
      .then((r) => data(r, returnTo)),
  ]);
  const kpiByKey = new Map(kpis.map((k) => [k.key, k]));
  const task = tasks.find((t) => t.id === report.task_id);
  const unavailable = report.kpis.filter((k) => k.status !== "ok" || k.value === null).length;

  return (
    <>
      <p className="mb-2 text-sm">
        <Link href={`${base}/reports`} className="text-accent hover:underline">
          All saved reports
        </Link>
      </p>
      <PageHeader title={`${report.title}: ${periodLabel(report)}`} description={`${reportCounts(report.kpis)}. Saved ${when(report.created_at, report.timezone)}.`} />
      <div className="mb-6 flex flex-col gap-3">
        {report.data_realm !== "live" ? (
          <div className="flex flex-wrap gap-2">
            <Badge tone="warning">{report.data_realm === "demo" ? "Demo data" : "Test data"}</Badge>
            <span className="text-[13px] text-fg-muted">Worked out from simulated accounts only, never mixed with live numbers.</span>
          </div>
        ) : null}
        {report.provisional ? (
          <InlineAlert tone="info" title="Provisional">
            A source may still revise some of these numbers for this period.
          </InlineAlert>
        ) : null}
        {unavailable ? (
          <InlineAlert tone="warning" title={`${unavailable} of ${report.kpis.length} unavailable, not zero`}>
            Each one says why below.
          </InlineAlert>
        ) : null}
      </div>

      {report.kpis.length === 0 ? (
        <Card>
          <p className="text-[13px] text-fg-muted">This report has no numbers: none of the ones asked for are in the registry.</p>
        </Card>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Numbers">
          {report.kpis.map((v) => {
            const kpi = kpiByKey.get(v.kpi);
            const name = kpiLabel(v.kpi, kpi?.name);
            const missing = v.status !== "ok" || v.value === null;
            return (
              <li key={v.kpi}>
                <Card role="group" aria-label={name} className="flex h-full flex-col gap-2 p-4">
                  <h2 className="text-[13px] font-medium text-fg-muted">
                    <GlossaryTerm id={v.kpi}>{name}</GlossaryTerm>
                  </h2>
                  <MetricValue
                    value={withDecimals(v.value, kpi?.decimals)}
                    status={v.status}
                    unit={v.unit}
                    currency={v.currency ?? null}
                    classification={v.classification}
                    reason={v.reason}
                    provisional={v.provisional}
                    realm={v.data_realm ?? report.data_realm}
                    size="lg"
                  />
                  {missing ? (
                    <p className="text-[13px] text-fg-muted">Unavailable, not zero: {v.reason ?? "no reason was given"}</p>
                  ) : (
                    <p className="text-[12px] text-fg-muted">{label(v.classification)}</p>
                  )}
                  <Disclosure className="mt-auto">
                    <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-[12px]">
                      <dt className="text-fg-muted">Registry name</dt>
                      <dd>
                        {kpi?.name ?? v.kpi} (version {v.version})
                      </dd>
                      <dt className="text-fg-muted">How it was classified</dt>
                      <dd>{label(missing ? "unavailable" : v.classification)}</dd>
                      {v.rows !== undefined ? (
                        <>
                          <dt className="text-fg-muted">Records used</dt>
                          <dd>{v.rows}</dd>
                        </>
                      ) : null}
                      {v.notes?.map((n) => (
                        <div key={n} className="contents">
                          <dt className="text-fg-muted">Note</dt>
                          <dd>{n}</dd>
                        </div>
                      ))}
                    </dl>
                    {v.calculation_id ? (
                      <Link
                        href={`${base}/analytics?calculation=${v.calculation_id}`}
                        className="mt-2 inline-block text-[12px] font-medium text-accent hover:underline"
                      >
                        See how it was worked out
                      </Link>
                    ) : null}
                  </Disclosure>
                </Card>
              </li>
            );
          })}
        </ul>
      )}

      <Disclosure label="Show report details" openLabel="Hide report details" className="mt-6">
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-[13px]">
          <dt className="text-fg-muted">Period</dt>
          <dd>
            {calendarDay(report.period_start)} to {calendarDay(report.period_end)} ({report.timezone})
          </dd>
          <dt className="text-fg-muted">From the task</dt>
          <dd>
            {task ? (
              <Link href={`${base}/schedules`} className="text-accent hover:underline">
                {task.title}
              </Link>
            ) : (
              "A task that was removed"
            )}
          </dd>
          <dt className="text-fg-muted">Summary as saved</dt>
          <dd>{report.summary}</dd>
          <dt className="text-fg-muted">Report ID</dt>
          <dd className="font-mono text-[12px]">{report.id}</dd>
        </dl>
      </Disclosure>
    </>
  );
}
