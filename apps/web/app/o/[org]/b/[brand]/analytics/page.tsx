import type { Schemas } from "@mos/api-client";
import { Badge, Button, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Drawer } from "@/components/drawer";
import { MetricValue } from "@/components/metric-value";
import { TrendChart } from "@/components/trend-chart";
import { api, data } from "@/lib/api";
import { FRESHNESS_LABEL, FRESHNESS_TONE, freshnessDetail, freshnessOf, staleSources, staleWarning } from "@/lib/freshness";
import { CLASSIFICATION_LABELS, type Classification, formatInput, storedInputs, withDecimals } from "@/lib/metrics";
import { problemState } from "@/lib/form";
import { defaultWindow } from "@/lib/periods";
import {
  bucketLabel,
  GRANULARITIES,
  GRANULARITY_LABEL,
  partialNote,
  type TrendQuery,
  trendQuery,
  trendSearch,
} from "@/lib/trends";

import { citeCalculation } from "../research/actions";
import { calculate, inspectPoint } from "./actions";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SHOWN_OBSERVATIONS = 200;
const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });
const label = (classification: string) => CLASSIFICATION_LABELS[classification as Classification] ?? classification;

export default async function Analytics({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const { calculation } = query;
  const window = defaultWindow(new Date());
  const trend = trendQuery(query, window);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const client = await api(`/o/${org}/b/${brand}/analytics`);
  const [kpis, sources, explained, series] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/sources", path).then((r) => data(r)),
    calculation && UUID.test(calculation)
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/calculations/{calculation_id}/explain", {
            params: { path: { org_id: org, brand_id: brand, calculation_id: calculation } },
          })
          .then((r) => data(r))
      : Promise.resolve(null),
    trend
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/series", {
            params: {
              path: { org_id: org, brand_id: brand },
              query: {
                kpi: trend.kpi,
                granularity: trend.by,
                period_start: trend.from,
                period_end: trend.to,
                realm: trend.realm,
                channel: trend.channel,
              },
            },
          })
          // A trend the API refuses (too many points, an unknown KPI) is explained, not an error page.
          .then((r): TrendResult =>
            r.response.status === 422 ? { refused: problemState(r.error).error } : { shown: data(r) },
          )
      : Promise.resolve(null),
  ]);
  const kpiByKey = new Map(kpis.map((k) => [k.key, k]));
  const sourceById = new Map(sources.map((s) => [s.id, s]));
  const categories = [...new Set(kpis.map((k) => k.category))].sort();
  const calc = explained?.calculation;
  const kpi = calc ? kpiByKey.get(calc.kpi_key) : undefined;
  const scope = calc ? Object.entries(calc.scope).filter(([, v]) => v !== null && v !== "") : [];
  const stale = staleWarning(explained ? staleSources(explained.sources) : []);

  return (
    <>
      <PageHeader
        title="Analytics"
        description="Calculate any KPI from the registry over measured data. Every value shows how it was classified and opens an inspector with its formula, inputs and the raw platform records behind it. Demo data is calculated separately and never mixed with live numbers."
      />
      <p className="mb-4 text-sm">
        <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/analytics/hero-posts`}>
          Posts doing better than usual
        </Link>
        <span className="text-fg-muted"> · which published posts beat the brand&apos;s usual ones, and why</span>
      </p>
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <div className="flex flex-col gap-3">
          {!calc ? (
            <Card>
              <EmptyState title="No KPI selected">Choose a KPI and period, then calculate it.</EmptyState>
            </Card>
          ) : (
            <Card role="region" aria-label="KPI result" className="flex flex-col gap-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="font-medium">
                    {kpi?.name ?? calc.kpi_key} <span className="text-fg-muted">v{calc.kpi_version}</span>
                  </h2>
                  <p className="text-[13px] text-fg-muted">
                    {calc.period_start} to {calc.period_end} · {label(calc.classification)} ·{" "}
                    {calc.data_realm === "demo" ? "demo realm" : `${calc.data_realm} realm`}
                  </p>
                </div>
                <Drawer trigger="Inspect" title={`How ${kpi?.name ?? calc.kpi_key} was calculated`}>
                  <Inspector explained={explained} kpi={kpi} sourceName={(id) => sourceById.get(id)?.name ?? id} />
                </Drawer>
              </div>
              <MetricValue
                value={withDecimals(calc.value, kpi?.decimals)}
                status={calc.status}
                unit={calc.unit}
                currency={calc.currency}
                classification={calc.classification}
                reason={calc.reason}
                provisional={calc.provisional}
                realm={calc.data_realm}
                size="lg"
              />
              {calc.status !== "ok" ? (
                <InlineAlert tone="warning" title="Unavailable, not zero">
                  {calc.reason ?? "No reason was given."}
                </InlineAlert>
              ) : null}
              {stale ? (
                <InlineAlert tone="warning" title="Stale data">
                  {stale}
                </InlineAlert>
              ) : null}
              {calc.provisional ? (
                <p className="text-[13px] text-fg-muted">
                  Provisional: a source may still revise numbers for this period.
                </p>
              ) : null}
              {scope.length || calc.notes.length ? (
                <ul className="list-disc pl-5 text-[13px] text-fg-muted">
                  {scope.map(([k, v]) => (
                    <li key={k}>
                      {k.replaceAll("_", " ")}: {String(v)}
                    </li>
                  ))}
                  {calc.notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              ) : null}
              {calc.status === "ok" ? (
                <ActionForm
                  action={citeCalculation.bind(null, org, brand, calc.id)}
                  submitLabel="Cite in research"
                  pendingLabel="Adding…"
                  variant="secondary"
                  className="flex flex-col gap-2"
                />
              ) : null}
            </Card>
          )}
        </div>
        <Card role="region" aria-labelledby="calculate-heading">
          <h2 id="calculate-heading" className="mb-4 font-medium">
            Calculate a KPI
          </h2>
          <ActionForm action={calculate.bind(null, org, brand)} submitLabel="Calculate">
            <Field id="kpi" label="KPI">
              <Select id="kpi" name="kpi" defaultValue={calc?.kpi_key ?? "ctr"}>
                {categories.map((c) => (
                  <optgroup key={c} label={c}>
                    {kpis
                      .filter((k) => k.category === c)
                      .map((k) => (
                        <option key={k.key} value={k.key}>
                          {k.name}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </Select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field id="period_start" label="From">
                <Input id="period_start" name="period_start" type="date" defaultValue={calc?.period_start ?? window.start} required />
              </Field>
              <Field id="period_end" label="To">
                <Input id="period_end" name="period_end" type="date" defaultValue={calc?.period_end ?? window.end} required />
              </Field>
            </div>
            <Field id="realm" label="Data" hint="Demo data comes from simulated sources and is never combined with live data.">
              <Select id="realm" name="realm" defaultValue={calc?.data_realm === "demo" ? "demo" : "live"}>
                <option value="live">Live</option>
                <option value="demo">Demo</option>
              </Select>
            </Field>
            <Field id="channel" label="Channel (optional)">
              <Input id="channel" name="channel" placeholder="for example social" pattern="[a-z0-9_.:\-]+" />
            </Field>
            {sources.length > 1 ? (
              <Field id="data_source_id" label="Source" hint="Pick one when two sources report the same metric.">
                <Select id="data_source_id" name="data_source_id" defaultValue="">
                  <option value="">All sources</option>
                  {sources.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                      {s.data_realm === "demo" ? " (demo)" : ""}
                    </option>
                  ))}
                </Select>
              </Field>
            ) : null}
          </ActionForm>
        </Card>
      </div>
      <Trend
        org={org}
        brand={brand}
        calculation={calculation && UUID.test(calculation) ? calculation : null}
        trend={trend}
        series={series}
        window={window}
        kpis={kpis}
        categories={categories}
        sources={sources}
      />
    </>
  );
}

type Explained = Schemas["ExplainOut"];
type Kpi = Schemas["KpiOut"];
// The fields the trend uses; `period` is left out because the client types it more loosely.
type Series = Omit<Schemas["SeriesOut"], "points"> & {
  points: (Omit<Schemas["SeriesPointOut"], "value"> & { value: Omit<Schemas["MetricValue"], "period"> })[];
};
type TrendResult = { shown: Series } | { refused: string | undefined };
type Source = Schemas["SourceOut"];

function Trend({
  org,
  brand,
  calculation,
  trend,
  series,
  window,
  kpis,
  categories,
  sources,
}: {
  org: string;
  brand: string;
  calculation: string | null;
  trend: TrendQuery | null;
  series: TrendResult | null;
  window: { start: string; end: string };
  kpis: Kpi[];
  categories: string[];
  sources: Source[];
}) {
  const shown = series && "shown" in series ? series.shown : null;
  const kpi = trend ? kpis.find((k) => k.key === trend.kpi) : undefined;
  const name = kpi?.name ?? trend?.kpi ?? "";
  const used = shown ? sources.filter((s) => shown.source_ids.includes(s.id)) : [];
  const stale = staleWarning(staleSources(used));
  const points = (shown?.points ?? []).map((p) => ({
    start: p.period_start,
    end: p.period_end,
    value: p.value.status === "ok" ? p.value.value : null,
    reason: p.value.reason ?? null,
    classification: p.value.classification,
    provisional: p.value.provisional ?? false,
    currency: p.value.currency ?? null,
    days: p.days,
    daysWithData: p.days_with_data,
  }));
  const available = points.filter((p) => p.value !== null).length;
  const back = trend ? trendSearch(trend) : "";
  return (
    <section aria-labelledby="trend-heading" className="mt-8 flex flex-col gap-3">
      <h2 id="trend-heading" className="font-medium">
        Trend
      </h2>
      <form method="get" role="search" aria-label="Trend filters" className="flex flex-wrap items-end gap-3">
        {calculation ? <input type="hidden" name="calculation" value={calculation} /> : null}
        <Field id="trend_kpi" label="Trend KPI">
          <Select id="trend_kpi" name="trend" defaultValue={trend?.kpi ?? "ctr"}>
            {categories.map((c) => (
              <optgroup key={c} label={c}>
                {kpis
                  .filter((k) => k.category === c)
                  .map((k) => (
                    <option key={k.key} value={k.key}>
                      {k.name}
                    </option>
                  ))}
              </optgroup>
            ))}
          </Select>
        </Field>
        <Field id="trend_by" label="Each point is a">
          <Select id="trend_by" name="by" defaultValue={trend?.by ?? "day"}>
            {GRANULARITIES.map((g) => (
              <option key={g} value={g}>
                {GRANULARITY_LABEL[g]}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="trend_from" label="Trend from">
          <Input id="trend_from" name="from" type="date" defaultValue={trend?.from ?? window.start} required />
        </Field>
        <Field id="trend_to" label="Trend to">
          <Input id="trend_to" name="to" type="date" defaultValue={trend?.to ?? window.end} required />
        </Field>
        <Field id="trend_data" label="Trend data">
          <Select id="trend_data" name="data" defaultValue={trend?.realm ?? "live"}>
            <option value="live">Live</option>
            <option value="demo">Demo</option>
          </Select>
        </Field>
        <Field id="trend_channel" label="Trend channel">
          <Input
            id="trend_channel"
            name="channel"
            defaultValue={trend?.channel ?? ""}
            placeholder="all channels"
            pattern="[a-z0-9_.:\-]+"
          />
        </Field>
        <Button type="submit" variant="secondary">
          Show trend
        </Button>
      </form>
      <Card role="region" aria-label="KPI trend" className="flex flex-col gap-4">
        {!trend ? (
          <EmptyState title="No trend shown">
            Choose a KPI and a period to see it day by day, week by week or month by month.
          </EmptyState>
        ) : series && "refused" in series ? (
          <InlineAlert tone="warning" title="This trend cannot be shown">
            {series.refused ?? "Choose another KPI or period."}
          </InlineAlert>
        ) : shown ? (
          <>
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="font-medium">
                {name} <span className="text-fg-muted">v{shown.version}</span>
              </h3>
              <p className="text-[13px] text-fg-muted">
                By {shown.granularity}, {bucketLabel(shown.period_start, trend.by)} to{" "}
                {bucketLabel(shown.points[shown.points.length - 1]?.period_start ?? shown.period_end, trend.by)} ·{" "}
                {available} of {points.length} points available
                {shown.realm === "demo" ? " · " : ""}
                {shown.realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
              </p>
            </div>
            {available ? (
              <TrendChart name={name} points={points} unit={shown.unit} by={trend.by} />
            ) : (
              <EmptyState title="Unavailable, not zero">
                No point in this period has the data this KPI needs. Gaps are never drawn as zero.
              </EmptyState>
            )}
            {stale ? (
              <InlineAlert tone="warning" title="Stale data">
                {stale}
              </InlineAlert>
            ) : null}
            {shown.notes.length ? (
              <ul className="list-disc pl-5 text-[13px] text-fg-muted">
                {shown.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            ) : null}
            <p className="text-[13px] text-fg-muted">
              Points are worked out when you look and are not stored. Inspect one to store it and see the
              records behind it.
            </p>
            <details>
              <summary className="cursor-pointer text-[13px] font-medium">Table view</summary>
              <table className="mt-3 w-full text-[13px]">
                <caption className="sr-only">{name} by {shown.granularity}</caption>
                <thead>
                  <tr className="text-left text-fg-muted">
                    <th scope="col" className="py-1 pr-3 font-medium">
                      Period
                    </th>
                    <th scope="col" className="py-1 pr-3 font-medium">
                      Value
                    </th>
                    <th scope="col" className="py-1 font-medium">
                      <span className="sr-only">Inspect</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {shown.points.map((p, i) => (
                    <tr key={p.period_start} className="border-t border-border align-top">
                      <th scope="row" className="py-2 pr-3 text-left font-normal">
                        {bucketLabel(p.period_start, trend.by)}
                      </th>
                      <td className="py-2 pr-3">
                        <MetricValue
                          value={p.value.value}
                          status={p.value.status}
                          unit={p.value.unit}
                          currency={p.value.currency ?? null}
                          classification={p.value.classification}
                          reason={p.value.reason}
                          provisional={p.value.provisional}
                          realm={p.value.data_realm}
                        />
                        {p.value.status !== "ok" ? (
                          <span className="block text-fg-muted">{p.value.reason}</span>
                        ) : null}
                        {partialNote(points[i]!) ? (
                          <span className="block text-fg-muted">{partialNote(points[i]!)}</span>
                        ) : null}
                      </td>
                      <td className="py-1">
                        {p.value.status === "ok" ? (
                          <ActionForm
                            action={inspectPoint.bind(null, org, brand, back)}
                            submitLabel="Inspect"
                            pendingLabel="Opening…"
                            variant="secondary"
                            className="flex flex-col items-end gap-2"
                          >
                            <input type="hidden" name="kpi" value={shown.kpi} />
                            <input type="hidden" name="period_start" value={p.period_start} />
                            <input type="hidden" name="period_end" value={p.period_end} />
                            <input type="hidden" name="realm" value={shown.realm} />
                            {shown.channel ? <input type="hidden" name="channel" value={shown.channel} /> : null}
                          </ActionForm>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </>
        ) : null}
      </Card>
    </section>
  );
}

function Inspector({
  explained,
  kpi,
  sourceName,
}: {
  explained: Explained;
  kpi: Kpi | undefined;
  sourceName: (id: string) => string;
}) {
  const calc = explained.calculation;
  const unitOf = (metric: string) => kpi?.inputs[metric] ?? "count";
  const observations = explained.observations.slice(0, SHOWN_OBSERVATIONS);
  const { sums, context } = storedInputs(calc.inputs);
  return (
    <>
      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Definition</h3>
        <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[9rem_1fr]">
          <dt className="text-fg-muted">KPI</dt>
          <dd>
            {kpi?.name ?? calc.kpi_key} ({calc.kpi_key}, version {calc.kpi_version})
          </dd>
          <dt className="text-fg-muted">Formula</dt>
          <dd className="font-mono">{explained.formula}</dd>
          <dt className="text-fg-muted">Classification</dt>
          <dd>{label(calc.classification)}</dd>
          {kpi ? (
            <>
              <dt className="text-fg-muted">Direction</dt>
              <dd>{kpi.direction.replaceAll("_", " ")}</dd>
            </>
          ) : null}
          <dt className="text-fg-muted">Calculated</dt>
          <dd>
            {when(calc.computed_at)} by {calc.computed_by_type}
          </dd>
          {kpi?.notes ? (
            <>
              <dt className="text-fg-muted">Limitations</dt>
              <dd>{kpi.notes}</dd>
            </>
          ) : null}
        </dl>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Inputs</h3>
        {sums.length === 0 ? (
          <p className="text-[13px] text-fg-muted">No inputs were found for this scope and period.</p>
        ) : (
          <table className="text-[13px]">
            <tbody>
              {sums.map(([name, v]) => (
                <tr key={name} className="border-b border-border">
                  <th scope="row" className="py-1 pr-4 text-left font-normal text-fg-muted">
                    {name}
                  </th>
                  <td className="py-1 tabular-nums">{formatInput(v, unitOf(name), calc.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {context.length ? (
          <p className="text-[13px] text-fg-muted">
            Context: {context.map(([k, v]) => `${k.replaceAll("_", " ")} ${v}`).join(", ")}
          </p>
        ) : null}
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Observations ({explained.observations.length})</h3>
        {explained.observations.length > SHOWN_OBSERVATIONS ? (
          <p className="text-[13px] text-fg-muted">Showing the first {SHOWN_OBSERVATIONS}.</p>
        ) : null}
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-border text-left text-fg-muted">
                <th className="py-1 pr-3 font-normal">Period</th>
                <th className="py-1 pr-3 font-normal">Metric</th>
                <th className="py-1 pr-3 font-normal">Value</th>
                <th className="py-1 pr-3 font-normal">Source</th>
              </tr>
            </thead>
            <tbody>
              {observations.map((o) => (
                <tr key={o.id} className="border-b border-border">
                  <td className="py-1 pr-3">
                    {o.period_start === o.period_end ? o.period_start : `${o.period_start} to ${o.period_end}`}
                  </td>
                  <td className="py-1 pr-3">
                    {o.metric_key}
                    {o.supersedes_id ? <span className="text-fg-muted"> (correction)</span> : null}
                  </td>
                  <td className="py-1 pr-3 tabular-nums">
                    {o.value_status === "present" ? formatInput(o.value, unitOf(o.metric_key), o.currency) : o.value_status}
                  </td>
                  <td className="py-1 pr-3">{sourceName(o.data_source_id)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Raw records</h3>
        <ul className="flex flex-col gap-2 text-[13px]">
          {explained.runs.map((r) => (
            <li key={r.id} className="rounded-md border border-border p-2">
              <p>
                {sourceName(r.data_source_id)} · {r.window_start} to {r.window_end} · {r.records} records · fetched{" "}
                {when(r.started_at)}
              </p>
              <p className="break-all font-mono text-fg-muted">SHA-256 {r.raw_sha256 ?? "not stored"}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Sources</h3>
        <ul className="flex flex-col gap-1 text-[13px]">
          {explained.sources.map((s) => (
            <li key={s.id} className="flex flex-col gap-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span>{s.name}</span>
                <Badge>{s.kind}</Badge>
                <Badge tone={FRESHNESS_TONE[freshnessOf(s.freshness)]}>{FRESHNESS_LABEL[freshnessOf(s.freshness)]}</Badge>
                {s.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                {s.status !== "active" ? <Badge>{s.status}</Badge> : null}
              </div>
              <p className="text-fg-muted">{freshnessDetail(s, when)}</p>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
