import type { Schemas } from "@mos/api-client";
import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Drawer } from "@/components/drawer";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { FRESHNESS_LABEL, FRESHNESS_TONE, freshnessDetail, freshnessOf, staleSources, staleWarning } from "@/lib/freshness";
import { CLASSIFICATION_LABELS, type Classification, formatInput, storedInputs } from "@/lib/metrics";
import { defaultWindow } from "@/lib/periods";

import { calculate } from "./actions";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SHOWN_OBSERVATIONS = 200;
const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });
const label = (classification: string) => CLASSIFICATION_LABELS[classification as Classification] ?? classification;

export default async function Analytics({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ calculation?: string }>;
}) {
  const { org, brand } = await params;
  const { calculation } = await searchParams;
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const client = await api(`/o/${org}/b/${brand}/analytics`);
  const [kpis, sources, explained] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/sources", path).then((r) => data(r)),
    calculation && UUID.test(calculation)
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/calculations/{calculation_id}/explain", {
            params: { path: { org_id: org, brand_id: brand, calculation_id: calculation } },
          })
          .then((r) => data(r))
      : Promise.resolve(null),
  ]);
  const kpiByKey = new Map(kpis.map((k) => [k.key, k]));
  const sourceById = new Map(sources.map((s) => [s.id, s]));
  const categories = [...new Set(kpis.map((k) => k.category))].sort();
  const window = defaultWindow(new Date());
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
                value={calc.value}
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
            </Card>
          )}
        </div>
        <Card>
          <h2 className="mb-4 font-medium">Calculate a KPI</h2>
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
    </>
  );
}

type Explained = Schemas["ExplainOut"];
type Kpi = Schemas["KpiOut"];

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
