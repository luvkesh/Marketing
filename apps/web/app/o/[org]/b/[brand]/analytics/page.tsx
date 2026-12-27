import type { Schemas } from "@mos/api-client";
import { Badge, Button, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Term } from "@mos/ui";
import type { ReactNode } from "react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { FocusOnArrival } from "@/components/focus-on-arrival";
import { Drawer } from "@/components/drawer";
import { KpiName } from "@/components/kpi-name";
import { MetricValue } from "@/components/metric-value";
import { MoreFields } from "@/components/more-fields";
import { ResultsOverview } from "@/components/results-overview";
import { TrendChart } from "@/components/trend-chart";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";
import { FRESHNESS_LABEL, FRESHNESS_TONE, freshnessDetail, freshnessOf, staleSources, staleWarning } from "@/lib/freshness";
import { GLOSSARY } from "@/lib/glossary";
import { MONEY_PAGE_KPIS, categoryName, kpiName } from "@/lib/kpi-names";
import { channelName, sourceName as sourceTitle } from "@/lib/integrations";
import { postsByExternalId } from "@/lib/results";
import { MODELS } from "@/lib/sales";
import { CLASSIFICATION_LABELS, type Classification, formatInput, storedInputs, withDecimals } from "@/lib/metrics";
import { plainReason } from "@/lib/comparisons";
import { problemState } from "@/lib/form";
import { dayLabel, defaultWindow } from "@/lib/periods";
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
const label = (classification: string) => CLASSIFICATION_LABELS[classification as Classification] ?? classification;
const CLASSIFIED = ["measured", "calculated", "estimated", "forecast", "proxy"] as const;
/** The classification in plain words, with the platform's term and a line on demand. */
function Classified({ classification }: { classification: string }): ReactNode {
  const key = CLASSIFIED.find((c) => c === classification);
  if (!key) return label(classification);
  const entry = GLOSSARY[key];
  return (
    <Term term={entry.term} explanation={entry.explanation}>
      {label(classification)}
    </Term>
  );
}
const DIRECTION: Record<string, string> = {
  higher_is_better: "Higher is better",
  lower_is_better: "Lower is better",
  target_range: "Best inside a range",
};

export default async function Analytics({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const query = await searchParams;
  const { calculation } = query;
  const window = defaultWindow(new Date(), 30, zone);
  const trend = trendQuery(query, window);
  // A period that ends before it starts is explained here, not sent for the API to refuse.
  const reversed = trend !== null && trend.to < trend.from;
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
    reversed
      ? Promise.resolve<TrendResult>({ refused: "The period must end on or after its first day." })
      : trend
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
  const plainName = (key: string) => kpiName(key, kpiByKey.get(key)?.name);
  const sourceById = new Map(sources.map((s) => [s.id, s]));
  // Money numbers are worked out on the Money page, so they are not offered here.
  const checkable = kpis.filter((k) => !MONEY_PAGE_KPIS.has(k.key));
  const categories = [...new Set(checkable.map((k) => k.category))].sort();
  // Which post in the Studio each reading of a post came from (the readings carry the
  // platform's post id only). Newest 200 posts; an older one is named by its id, unlinked.
  const posts = explained?.observations.some((o) => o.entity_type === "post")
    ? postsByExternalId(
        await client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
            params: { path: { org_id: org, brand_id: brand }, query: { status: "published" } },
          })
          .then((r) => r.data ?? []),
      )
    : new Map<string, { adaptation: string; title: string | null }>();
  const calc = explained?.calculation;
  const kpi = calc ? kpiByKey.get(calc.kpi_key) : undefined;
  const scope = calc ? Object.entries(calc.scope).filter(([, v]) => v !== null && v !== "") : [];
  const stale = staleWarning(explained ? staleSources(explained.sources) : []);
  // The page's Real/Sample switch (ResultsOverview reads `sample=1`); the forms follow it.
  const sampleRealm = query.sample === "1" ? "demo" : "live";
  // The brand's channels, from its sources, so nobody types an internal key.
  const channels = [...new Set(sources.map((s) => s.channel).filter((c): c is string => Boolean(c)))].sort();

  return (
    <>
      <PageHeader
        title="Results"
        description="How your numbers moved, straight from your connected accounts. Every figure shows where it came from, and demo numbers stay apart from real ones."
      />
      <p className="mb-4 text-sm">
        <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/analytics/hero-posts`}>
          Posts doing better than usual
        </Link>
        <span className="text-fg-muted"> · which published posts beat the brand&apos;s usual ones, and why</span>
      </p>
      <ResultsOverview org={org} brand={brand} query={query} />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex flex-col gap-3">
          {!calc ? (
            <Card>
              <EmptyState title="No number chosen yet">Choose a number and a period, then calculate it.</EmptyState>
            </Card>
          ) : (
            <Card
              role="region"
              aria-label="Your result"
              id="result"
              tabIndex={-1}
              className="flex scroll-mt-4 flex-col gap-4"
            >
              {/* Calculate lands here (#result): focus follows, so the result is read out. */}
              <FocusOnArrival id="result" token={calc.id} />
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="font-medium">
                    <KpiName id={calc.kpi_key} registryName={kpi?.name} />
                  </h2>
                  <p className="text-[0.8125rem] text-fg-muted">
                    {dayLabel(calc.period_start)} to {dayLabel(calc.period_end)} · <Classified classification={calc.classification} /> ·{" "}
                    {calc.data_realm === "demo" ? "demo numbers" : `${calc.data_realm} numbers`}
                  </p>
                </div>
                <Drawer trigger="How it was worked out" title={`${plainName(calc.kpi_key)}: how it was worked out`}>
                  <Inspector
                    explained={explained}
                    kpi={kpi}
                    sourceName={(id) => {
                      const found = sourceById.get(id);
                      return found ? sourceTitle(found) : id;
                    }}
                    when={(iso) => dateTime(iso, zone)}
                    postOf={(ref) => {
                      const found = posts.get(ref);
                      return found
                        ? { href: `/o/${org}/b/${brand}/studio/adaptations/${found.adaptation}`, title: found.title }
                        : null;
                    }}
                  />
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
                  {plainReason(calc.reason)}
                </InlineAlert>
              ) : null}
              {stale ? (
                <InlineAlert tone="warning" title="Data may be out of date">
                  {stale}
                </InlineAlert>
              ) : null}
              {calc.provisional ? (
                <p className="text-[0.8125rem] text-fg-muted">
                  These numbers may still change: a source can still correct this period.
                </p>
              ) : null}
              <Disclosure>
                <ul className="list-disc pl-5 text-[0.8125rem] text-fg-muted">
                  <li>Formula version {calc.kpi_version}</li>
                  {scope.map(([k, v]) => (
                    <li key={k}>
                      {k.replaceAll("_", " ")}: {String(v)}
                    </li>
                  ))}
                  {calc.notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              </Disclosure>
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
            Check a number
          </h2>
          {/* Keyed by the Real/Sample switch so its fields follow it after a client navigation;
              the view's own `sample` and `days` ride along so the numbers above stay put. */}
          <ActionForm key={sampleRealm} action={calculate.bind(null, org, brand)} submitLabel="Calculate">
            <ViewKept sample={query.sample} days={query.days} />
            <Field id="kpi" label="Number">
              <KpiOptions id="kpi" name="kpi" defaultValue={calc?.kpi_key ?? "ctr"} kpis={checkable} categories={categories} />
            </Field>
            <div className="grid grid-cols-1 gap-3 min-[400px]:grid-cols-2">
              <Field id="period_start" label="From">
                <Input id="period_start" name="period_start" type="date" defaultValue={calc?.period_start ?? window.start} required />
              </Field>
              <Field id="period_end" label="To">
                <Input id="period_end" name="period_end" type="date" defaultValue={calc?.period_end ?? window.end} required />
              </Field>
            </div>
            <Field id="realm" label="Data" hint="Demo numbers come from simulated accounts and are never added to real ones.">
              <Select id="realm" name="realm" defaultValue={calc ? (calc.data_realm === "demo" ? "demo" : "live") : sampleRealm}>
                <option value="live">Live</option>
                <option value="demo">Demo</option>
              </Select>
            </Field>
            <MoreFields label="Narrow it down">
            <Field id="channel" label="Channel" hint="Count one channel only.">
              <ChannelOptions id="channel" name="channel" channels={channels} defaultValue="" />
            </Field>
            {sources.length > 1 ? (
              <Field id="data_source_id" label="Source" hint="Pick one when two accounts report the same number.">
                <Select id="data_source_id" name="data_source_id" defaultValue="">
                  <option value="">All sources</option>
                  {sources.map((s) => (
                    <option key={s.id} value={s.id}>
                      {sourceTitle(s)}
                      {s.data_realm === "demo" ? " (demo)" : ""}
                    </option>
                  ))}
                </Select>
              </Field>
            ) : null}
            </MoreFields>
            <MoreFields label="How sales are credited">
              <p className="text-[0.8125rem] text-fg-muted">
                Only for numbers built on sales credited to ads, such as sales for each unit spent on ads. The same
                choices as on the Money page.
              </p>
              <Field id="attribution_model" label="Credit each order to">
                <Select id="attribution_model" name="attribution_model" defaultValue="last_touch">
                  {MODELS.map((m) => (
                    <option key={m.key} value={m.key}>
                      {m.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="attribution_days" label="Count visits up to this many days before each order">
                <Input id="attribution_days" name="attribution_days" type="number" min={1} max={90} defaultValue={30} />
              </Field>
            </MoreFields>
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
        sampleRealm={sampleRealm}
        view={{ sample: query.sample, days: query.days }}
        channels={channels}
        kpis={checkable}
        categories={categories}
        sources={sources}
      />
    </>
  );
}

/** The brand's channels by name, with "All channels" first (sent as no channel). */
function ChannelOptions({
  id,
  name,
  channels,
  defaultValue,
}: {
  id: string;
  name: string;
  channels: string[];
  defaultValue: string;
}) {
  return (
    <Select id={id} name={name} defaultValue={defaultValue}>
      <option value="">All channels</option>
      {channels.map((c) => (
        <option key={c} value={c}>
          {channelName(c)}
        </option>
      ))}
    </Select>
  );
}

/** The registry's numbers by their plain names, grouped by plain category names. */
function KpiOptions({
  id,
  name,
  defaultValue,
  kpis,
  categories,
}: {
  id: string;
  name: string;
  defaultValue: string;
  kpis: Kpi[];
  categories: string[];
}) {
  return (
    <Select id={id} name={name} defaultValue={defaultValue}>
      {categories.map((c) => (
        <optgroup key={c} label={categoryName(c)}>
          {kpis
            .filter((k) => k.category === c)
            .map((k) => (
              <option key={k.key} value={k.key}>
                {kpiName(k.key, k.name)}
              </option>
            ))}
        </optgroup>
      ))}
    </Select>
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
  sampleRealm,
  view,
  channels,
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
  sampleRealm: "live" | "demo";
  view: { sample?: string; days?: string };
  channels: string[];
  kpis: Kpi[];
  categories: string[];
  sources: Source[];
}) {
  const shown = series && "shown" in series ? series.shown : null;
  const kpi = trend ? kpis.find((k) => k.key === trend.kpi) : undefined;
  const name = trend ? kpiName(trend.kpi, kpi?.name) : "";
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
        Over time
      </h2>
      {/* The fragment brings the reader back to this section after "Show trend", not the top. */}
      <form
        key={`${sampleRealm}:${back}`}
        method="get"
        action="#trend-heading"
        role="search"
        aria-label="Trend filters"
        className="grid grid-cols-1 items-end gap-3 min-[400px]:grid-cols-2 @[40rem]/main:grid-cols-3"
      >
        {calculation ? <input type="hidden" name="calculation" value={calculation} /> : null}
        <ViewKept sample={view.sample} days={view.days} />
        <Field id="trend_kpi" label="Number to follow">
          <KpiOptions id="trend_kpi" name="trend" defaultValue={trend?.kpi ?? "ctr"} kpis={kpis} categories={categories} />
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
          <Select id="trend_data" name="data" defaultValue={trend?.realm ?? sampleRealm}>
            <option value="live">Live</option>
            <option value="demo">Demo</option>
          </Select>
        </Field>
        <Field id="trend_channel" label="Trend channel">
          <ChannelOptions
            id="trend_channel"
            name="channel"
            channels={trend?.channel && !channels.includes(trend.channel) ? [...channels, trend.channel] : channels}
            defaultValue={trend?.channel ?? ""}
          />
        </Field>
        <Button type="submit" variant="secondary" className="justify-self-start">
          Show trend
        </Button>
      </form>
      <Card role="region" aria-label="Number over time" className="flex flex-col gap-4">
        {!trend ? (
          <EmptyState title="No trend shown">
            Choose a number and a period to see it day by day, week by week or month by month.
          </EmptyState>
        ) : series && "refused" in series ? (
          <InlineAlert tone="warning" title="This trend cannot be shown">
            {series.refused ?? "Choose another number or period."}
          </InlineAlert>
        ) : shown ? (
          <>
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="font-medium">
                <KpiName id={shown.kpi} registryName={kpi?.name} />
              </h3>
              <p className="text-[0.8125rem] text-fg-muted">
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
                No point in this period has the data this number needs. Gaps are never drawn as zero.
              </EmptyState>
            )}
            {stale ? (
              <InlineAlert tone="warning" title="Data may be out of date">
                {stale}
              </InlineAlert>
            ) : null}
            <Disclosure label="How this is worked out" openLabel="Hide how this is worked out">
              <ul className="list-disc pl-5 text-[0.8125rem] text-fg-muted">
                <li>Formula version {shown.version}.</li>
                <li>
                  Points are worked out when you look and are not stored. Open one from the table to store it and see
                  the records behind it.
                </li>
                {shown.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </Disclosure>
            <Disclosure label="Show as a table" openLabel="Hide the table">
              <div className="mos-table-scroll">
                {/* In a narrow column each period is a short list, so See details stays in view. */}
                <table className="mos-table-stack w-full text-[0.8125rem]">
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
                        <span className="sr-only">Details</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.points.map((p, i) => (
                      <tr key={p.period_start} className="border-t border-border align-top">
                        <th scope="row" className="py-2 pr-3 text-left font-normal">
                          {bucketLabel(p.period_start, trend.by)}
                        </th>
                        <td data-label="Value" className="py-2 pr-3">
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
                            <span className="block text-fg-muted">{plainReason(p.value.reason)}</span>
                          ) : null}
                          {partialNote(points[i]!) ? (
                            <span className="block text-fg-muted">{partialNote(points[i]!)}</span>
                          ) : null}
                        </td>
                        <td className="py-1">
                          {p.value.status === "ok" ? (
                            <ActionForm
                              action={inspectPoint.bind(null, org, brand, back)}
                              submitLabel="See details"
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
              </div>
            </Disclosure>
          </>
        ) : null}
      </Card>
    </section>
  );
}

/** What a reading is about: a link to the post in the Studio when known, else its id. */
function ReadingPost({
  entityType,
  entityId,
  postOf,
}: {
  entityType: string | null;
  entityId: string | null;
  postOf: (ref: string) => { href: string; title: string | null } | null;
}) {
  if (!entityId) return <span className="text-fg-muted">Whole account</span>;
  if (entityType !== "post") return <span className="break-all">{entityId}</span>;
  const post = postOf(entityId);
  return post ? (
    <Link className="text-accent hover:underline" href={post.href}>
      {post.title ?? "Open the post"}
    </Link>
  ) : (
    <span className="break-all text-fg-muted" title="Not found among the brand's newest 200 posts">
      Post {entityId}
    </span>
  );
}

function Inspector({
  explained,
  kpi,
  sourceName,
  when,
  postOf,
}: {
  explained: Explained;
  kpi: Kpi | undefined;
  sourceName: (id: string) => string;
  /** The post in the Studio a platform post id belongs to, when it is known. */
  postOf: (ref: string) => { href: string; title: string | null } | null;
  /** A moment on the brand's own clock. */
  when: (iso: string) => string;
}) {
  const calc = explained.calculation;
  const unitOf = (metric: string) => kpi?.inputs[metric] ?? "count";
  const observations = explained.observations.slice(0, SHOWN_OBSERVATIONS);
  const { sums, context } = storedInputs(calc.inputs);
  return (
    <>
      <section className="flex flex-col gap-2">
        <h3 className="font-medium">What it is</h3>
        <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
          <dt className="text-fg-muted">Number</dt>
          <dd>
            {kpiName(calc.kpi_key, kpi?.name)}: {kpi?.name ?? calc.kpi_key} in the registry ({calc.kpi_key}, version{" "}
            {calc.kpi_version})
          </dd>
          <dt className="text-fg-muted">Formula</dt>
          <dd className="font-mono">{explained.formula}</dd>
          <dt className="text-fg-muted">Kind of number</dt>
          <dd>
            <Classified classification={calc.classification} />
          </dd>
          {kpi ? (
            <>
              <dt className="text-fg-muted">Better when</dt>
              <dd>{DIRECTION[kpi.direction] ?? kpi.direction.replaceAll("_", " ")}</dd>
            </>
          ) : null}
          <dt className="text-fg-muted">Worked out</dt>
          <dd>
            {when(calc.computed_at)} by {calc.computed_by_type === "user" ? "a person" : calc.computed_by_type}
          </dd>
          {kpi?.notes ? (
            <>
              <dt className="text-fg-muted">Keep in mind</dt>
              <dd>{kpi.notes}</dd>
            </>
          ) : null}
        </dl>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Numbers it used</h3>
        {sums.length === 0 ? (
          <p className="text-[0.8125rem] text-fg-muted">Nothing was found for this period and these choices.</p>
        ) : (
          <table className="text-[0.8125rem]">
            <tbody>
              {sums.map(([name, v]) => (
                <tr key={name} className="border-b border-border">
                  <th scope="row" className="py-1 pr-4 text-left font-normal text-fg-muted">
                    {kpiName(name)}
                  </th>
                  <td className="py-1 tabular-nums">{formatInput(v, unitOf(name), calc.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {context.length ? (
          <p className="text-[0.8125rem] text-fg-muted">
            Also used: {context.map(([k, v]) => `${k.replaceAll("_", " ")} ${v}`).join(", ")}
          </p>
        ) : null}
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Readings from your accounts ({explained.observations.length})</h3>
        {explained.observations.length > SHOWN_OBSERVATIONS ? (
          <p className="text-[0.8125rem] text-fg-muted">Showing the first {SHOWN_OBSERVATIONS}.</p>
        ) : null}
        <div className="overflow-x-auto">
          <table className="w-full text-[0.8125rem]">
            <thead>
              <tr className="border-b border-border text-left text-fg-muted">
                <th className="py-1 pr-3 font-normal">Period</th>
                <th className="py-1 pr-3 font-normal">What</th>
                <th className="py-1 pr-3 font-normal">Value</th>
                <th className="py-1 pr-3 font-normal">From</th>
                <th className="py-1 pr-3 font-normal">Post</th>
              </tr>
            </thead>
            <tbody>
              {observations.map((o) => (
                <tr key={o.id} className="border-b border-border">
                  <td className="py-1 pr-3">
                    {o.period_start === o.period_end ? dayLabel(o.period_start) : `${dayLabel(o.period_start)} to ${dayLabel(o.period_end)}`}
                  </td>
                  <td className="py-1 pr-3">
                    {kpiName(o.metric_key)}
                    {o.supersedes_id ? <span className="text-fg-muted"> (correction)</span> : null}
                  </td>
                  <td className="py-1 pr-3 tabular-nums">
                    {o.value_status === "present" ? formatInput(o.value, unitOf(o.metric_key), o.currency) : o.value_status}
                  </td>
                  <td className="py-1 pr-3">{sourceName(o.data_source_id)}</td>
                  <td className="py-1 pr-3">
                    <ReadingPost entityType={o.entity_type} entityId={o.entity_id} postOf={postOf} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-medium">What the accounts sent</h3>
        <ul className="flex flex-col divide-y divide-border text-[0.8125rem]">
          {explained.runs.map((r) => (
            <li key={r.id} className="py-2">
              <p>
                {sourceName(r.data_source_id)} · {dayLabel(r.window_start)} to {dayLabel(r.window_end)} · {r.records} records · read{" "}
                {when(r.started_at)}
              </p>
              <p className="break-all font-mono text-fg-muted">SHA-256 {r.raw_sha256 ?? "not stored"}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="font-medium">Sources</h3>
        <ul className="flex flex-col gap-1 text-[0.8125rem]">
          {explained.sources.map((s) => (
            <li key={s.id} className="flex flex-col gap-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span>{sourceTitle(s)}</span>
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

/** The Results view's own query (Real/Sample and the days shown), carried by the forms below it
 * so pressing Calculate or Show trend does not switch the key numbers back. */
function ViewKept({ sample, days }: { sample?: string; days?: string }) {
  return (
    <>
      {sample === "1" ? <input type="hidden" name="sample" value="1" /> : null}
      {days && /^\d{1,3}$/.test(days) ? <input type="hidden" name="days" value={days} /> : null}
    </>
  );
}
