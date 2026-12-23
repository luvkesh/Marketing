import type { Schemas } from "@mos/api-client";
import { Badge, Button, Card, cn, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import { can, rightsIn } from "@/lib/roles";
import { costQuery, formatNanos, GROUP_LABEL, groupCaption, GROUPS, keyLabel, share } from "@/lib/costs";
import { quotaState } from "@/lib/cost-limits";
import { minorToDecimal } from "@/lib/money";
import { dateRange, dayLabel } from "@/lib/periods";

import { setLimit } from "./actions";
import { count } from "@/lib/numbers";

type Line = Schemas["CostLineOut"];
const QUOTA_LABEL = { day: "Today (UTC)", month: "This month (UTC)" } as const;
const LIMIT_NAME = { day: "daily", month: "monthly" } as const;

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
  const [me, report, quotas, brands] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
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
  // Spend limits need budget.manage (the Super Admin's); the API enforces it either way.
  const owner = can(rightsIn(me, org), "budget.manage");
  const totals = new Map(report.totals.map((t) => [t.currency, t]));
  const scopeName = query.scope === "brand" ? (brandName(brand) ?? "this brand") : "the organization";
  const caption = groupCaption(query.groupBy);

  return (
    <>
      <PageHeader
        title="Costs"
        description="What the AI cost you, by team, AI team member and task. Every try is counted, so every view adds up to the same total."
      />
      {/* On a wide screen: the table, and under it the owner's limit forms, beside one narrow
          column with the filter and the limits. The forms used to sit in that narrow column
          too, which made it several times as long as the table and left most of the screen
          empty beside it. On a narrow screen everything keeps its order in one column. */}
      <div
        className={cn(
          "grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]",
          owner && "xl:grid-rows-[auto_1fr]",
        )}
      >
        {/* min-w-0: a grid column is as wide as its widest child unless told it may shrink,
            and the table then pushed the whole page wider than a phone. */}
        <div className="flex min-w-0 flex-col gap-4">
          {query.problem ? <InlineAlert tone="warning" title={query.problem} /> : null}
          {query.scope === "organization" && report.limited_to_brands ? (
            <InlineAlert tone="info" title="Only your brands">
              You see the AI use of brands you can open. Use for the whole organization is not shown.
            </InlineAlert>
          ) : null}
          {report.lines.length === 0 ? (
            <Card>
              <EmptyState title="No AI use in this period">
                Nothing was spent on AI for {scopeName} from {dateRange(query.start, query.end)}.
              </EmptyState>
            </Card>
          ) : (
            <Card role="region" aria-label={caption} className="overflow-x-auto p-0">
              <h2 className="px-4 pt-4 font-medium">
                {caption}, {scopeName}
              </h2>
              <p className="px-4 pb-3 text-[13px] text-fg-muted">
                {dayLabel(query.start)} to {dayLabel(query.end)} · Measured
              </p>
              <table className="w-full text-sm">
                <thead className="border-y border-border text-left text-[13px] text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">{GROUP_LABEL[query.groupBy]}</th>
                    <th className="px-4 py-2 text-right font-medium">Cost</th>
                    <th className="px-4 py-2 text-right font-medium">Share</th>
                    <th className="px-4 py-2 text-right font-medium">Calls</th>
                    <th className="px-4 py-2 text-right font-medium">Attempts</th>
                    <th className="px-4 py-2 text-right font-medium">
                      <GlossaryTerm id="tokens">AI text read</GlossaryTerm>
                    </th>
                    <th className="px-4 py-2 text-right font-medium">
                      <GlossaryTerm id="tokens">AI text written</GlossaryTerm>
                    </th>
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
        <div className="flex flex-col gap-4 xl:col-start-2 xl:row-span-2 xl:row-start-1">
          <Card>
            <h2 className="mb-4 font-medium">Show costs</h2>
            <form method="get" action={base} className="flex flex-col gap-3">
              <div className="grid grid-cols-1 gap-3 min-[400px]:grid-cols-2">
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
              <Field id="scope" label="AI use for">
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
              {quotas.map((q) => {
                const state = quotaState(q, formatNanos(q.used_nanos, q.currency));
                return (
                  <li key={q.period} className="flex flex-col gap-0.5">
                    <span className="flex items-center justify-between gap-2">
                      <span>{QUOTA_LABEL[q.period]}</span>
                      {state.badge ? <Badge tone={state.badge.tone}>{state.badge.label}</Badge> : null}
                    </span>
                    <span className="text-fg-muted">
                      {state.line}
                      {q.source === "default" ? " (platform default)" : q.source === "plan" ? " (your plan’s limit)" : ""}
                    </span>
                  </li>
                );
              })}
            </ul>
            <p className="mt-3 text-[13px] text-fg-muted">
              The limits cover the whole organization. The AI stops once one is reached.
            </p>
          </Card>
        </div>
        {owner ? (
          <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] items-start gap-4 md:grid-cols-2 xl:col-start-1">
            {quotas.map((q) => (
              <Card key={q.period} role="region" aria-label={`Change the ${LIMIT_NAME[q.period]} limit`}>
                <h2 className="mb-1 font-medium">Change the {LIMIT_NAME[q.period]} limit</h2>
                <p className="mb-3 text-[13px] text-fg-muted">
                  Lowering applies at once. Raising asks you to confirm it&apos;s you with your second factor.
                </p>
                <ActionForm action={setLimit.bind(null, org, brand, q.period)} submitLabel="Save limit" resumeKey={q.period}>
                  <Field id={`limit-${q.period}`} label="Limit (USD)" hint="0 turns the AI off.">
                    <Input
                      id={`limit-${q.period}`}
                      name="limit"
                      inputMode="decimal"
                      defaultValue={minorToDecimal(q.limit_minor, q.currency)}
                      required
                    />
                  </Field>
                  <Field id={`reason-${q.period}`} label="Reason">
                    <Input id={`reason-${q.period}`} name="reason" required minLength={3} maxLength={500} />
                  </Field>
                </ActionForm>
              </Card>
            ))}
          </div>
        ) : null}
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
