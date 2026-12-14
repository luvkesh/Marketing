import type { Schemas } from "@mos/api-client";
import { Badge, Button, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";

import { api, data } from "@/lib/api";
import { costQuery, formatNanos, GROUP_LABEL, GROUPS, keyLabel, share } from "@/lib/costs";
import { formatMinor } from "@/lib/money";

type Line = Schemas["CostLineOut"];
const QUOTA_LABEL = { day: "Today (UTC)", month: "This month (UTC)" } as const;
const count = (n: number) => n.toLocaleString("en-IN");

export default async function Costs({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ start?: string; end?: string; group_by?: string; scope?: string }>;
}) {
  const { org, brand } = await params;
  const query = costQuery(await searchParams, new Date());
  const base = `/o/${org}/b/${brand}/costs`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [report, quotas, brands] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/costs", {
        params: {
          path: { org_id: org },
          query: {
            start: query.start,
            end: query.end,
            group_by: query.groupBy,
            brand_id: query.scope === "brand" ? brand : undefined,
          },
        },
      })
      .then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/model-quotas", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, base)),
  ]);
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const totals = new Map(report.totals.map((t) => [t.currency, t]));
  const scopeName = query.scope === "brand" ? (brandName(brand) ?? "this brand") : "the organization";
  const caption = `Costs by ${GROUP_LABEL[query.groupBy].toLowerCase()}`;

  return (
    <>
      <PageHeader
        title="Costs"
        description="What AI model calls cost, attributed to the department, agent and workflow that made them. Amounts come from the model gateway's ledger, one row per provider attempt with retries included, so every grouping adds up to the same total."
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <div className="flex flex-col gap-4">
          {query.problem ? <InlineAlert tone="warning" title={query.problem} /> : null}
          {query.scope === "organization" && report.limited_to_brands ? (
            <InlineAlert tone="info" title="Only your brands">
              You see the calls made for brands you can open. Organization-wide calls are not shown.
            </InlineAlert>
          ) : null}
          {report.lines.length === 0 ? (
            <Card>
              <EmptyState title="No model calls in this period">
                Nothing was spent on models for {scopeName} from {query.start} to {query.end}.
              </EmptyState>
            </Card>
          ) : (
            <Card role="region" aria-label={caption} className="overflow-x-auto p-0">
              <h2 className="px-4 pt-4 font-medium">
                {caption}, {scopeName}
              </h2>
              <p className="px-4 pb-3 text-[13px] text-fg-muted">
                {query.start} to {query.end} · Measured
              </p>
              <table className="w-full text-sm">
                <thead className="border-y border-border text-left text-[13px] text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">{GROUP_LABEL[query.groupBy]}</th>
                    <th className="px-4 py-2 text-right font-medium">Cost</th>
                    <th className="px-4 py-2 text-right font-medium">Share</th>
                    <th className="px-4 py-2 text-right font-medium">Calls</th>
                    <th className="px-4 py-2 text-right font-medium">Attempts</th>
                    <th className="px-4 py-2 text-right font-medium">Input tokens</th>
                    <th className="px-4 py-2 text-right font-medium">Output tokens</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {report.lines.map((line) => (
                    <Row
                      key={`${line.key}-${line.currency}`}
                      line={line}
                      label={keyLabel(query.groupBy, line.key, brandName)}
                      total={totals.get(line.currency)?.cost_nanos ?? 0}
                      muted={line.key === null}
                    />
                  ))}
                </tbody>
                <tfoot className="border-t border-border font-medium">
                  {report.totals.map((total) => (
                    <Row key={total.currency} line={total} label={`Total (${total.currency})`} total={total.cost_nanos} />
                  ))}
                </tfoot>
              </table>
            </Card>
          )}
          <p className="text-[13px] text-fg-muted">
            Only AI model calls are counted here. A call is one request from an agent or feature; attempts include
            retries and fallbacks to the backup provider, and each attempt is billed.
          </p>
        </div>
        <div className="flex flex-col gap-4">
          <Card>
            <h2 className="mb-4 font-medium">Show costs</h2>
            <form method="get" action={base} className="flex flex-col gap-3">
              <div className="grid grid-cols-2 gap-3">
                <Field id="start" label="From">
                  <Input id="start" name="start" type="date" defaultValue={query.start} required />
                </Field>
                <Field id="end" label="To">
                  <Input id="end" name="end" type="date" defaultValue={query.end} required />
                </Field>
              </div>
              <Field id="group_by" label="Group by">
                <Select id="group_by" name="group_by" defaultValue={query.groupBy}>
                  {GROUPS.map((g) => (
                    <option key={g} value={g}>
                      {GROUP_LABEL[g]}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="scope" label="Calls for">
                <Select id="scope" name="scope" defaultValue={query.scope}>
                  <option value="brand">This brand</option>
                  <option value="organization">The whole organization</option>
                </Select>
              </Field>
              <Button type="submit">Show</Button>
            </form>
          </Card>
          <Card role="region" aria-label="Spend limits">
            <h2 className="mb-3 font-medium">Spend limits</h2>
            <ul className="flex flex-col gap-3 text-sm">
              {quotas.map((q) => (
                <li key={q.period} className="flex flex-col gap-0.5">
                  <span className="flex items-center justify-between gap-2">
                    <span>{QUOTA_LABEL[q.period]}</span>
                    {q.exceeded ? <Badge tone="danger">Limit reached</Badge> : null}
                  </span>
                  <span className="text-fg-muted">
                    {formatNanos(q.used_nanos, q.currency)} of {formatMinor(q.limit_minor, q.currency)}
                    {q.source === "default" ? " (platform default)" : ""}
                  </span>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-[13px] text-fg-muted">
              The limits cover the whole organization. Model calls are refused once one is reached.
            </p>
          </Card>
        </div>
      </div>
    </>
  );
}

function Row({ line, label, total, muted = false }: { line: Line; label: string; total: number; muted?: boolean }) {
  return (
    <tr>
      <td className={muted ? "px-4 py-2 text-fg-muted" : "px-4 py-2"}>{label}</td>
      <td className="px-4 py-2 text-right tabular-nums">{formatNanos(line.cost_nanos, line.currency)}</td>
      <td className="px-4 py-2 text-right tabular-nums">{share(line.cost_nanos, total)}</td>
      <td className="px-4 py-2 text-right tabular-nums">{count(line.generations)}</td>
      <td className="px-4 py-2 text-right tabular-nums">{count(line.attempts)}</td>
      <td className="px-4 py-2 text-right tabular-nums">{count(line.input_tokens)}</td>
      <td className="px-4 py-2 text-right tabular-nums">{count(line.output_tokens)}</td>
    </tr>
  );
}
