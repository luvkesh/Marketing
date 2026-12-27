import { Badge, Card, PageHeader } from "@mos/ui";
import Link from "next/link";

import { GlossaryTerm } from "@/components/glossary-term";
import { MetricValue } from "@/components/metric-value";
import { MoneyByCampaign, MoneyCompared } from "@/components/money-comparison";
import { api, data } from "@/lib/api";
import { WINDOWS, aiLine, customersLine, labels, modelName, provenance, spendSplit, windowLine, windowOf, type Value } from "@/lib/commercial";
import { plainReason, spendCoverage } from "@/lib/comparisons";
import { formatMinor } from "@/lib/money";
import { moneyValue } from "@/lib/payment-links";
import { defaultCurrency } from "@/lib/preferences-server";
import { MODELS, modelOf, realmOf, sourceLabel } from "@/lib/sales";
import { count, countOf } from "@/lib/numbers";

/** A number with its model and window right under it, never one without the other. */
function Figure({
  label,
  value,
  term,
  testId,
  hide = "",
}: {
  label: string;
  value: Value;
  term?: string;
  testId: string;
  /** Notes said once for the whole page instead. */
  hide?: string | (string | null)[];
}) {
  const said = Array.isArray(hide) ? hide : [hide];
  return (
    <div className="flex min-w-0 flex-col gap-1" data-testid={testId}>
      <span className="text-sm text-fg-muted">{term ? <GlossaryTerm id={term}>{label}</GlossaryTerm> : label}</span>
      <MetricValue
        value={value.value}
        status={value.status}
        unit={value.unit}
        currency={value.currency ?? null}
        classification={value.classification}
        // The reason is written out right below, so it is not said twice (screen readers too).
        reason={null}
        provisional={value.provisional}
        realm={value.data_realm}
        size="lg"
      />
      {value.status !== "ok" && value.reason ? <span className="text-[0.8125rem]">{plainReason(value.reason)}</span> : null}
      <span className="text-[0.8125rem] text-fg-muted" data-testid="provenance">
        {provenance(value)}
      </span>
      {value.status === "ok"
        ? (value.notes ?? []).filter((n) => !said.includes(n)).map((n) => (
            <span key={n} className="text-[0.8125rem] text-fg-muted">
              {n}
            </span>
          ))
        : null}
    </div>
  );
}

/** Ad spend, the brand's own sales and what each ₹1 brought back (7.7.1). */
export default async function Money({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ data?: string | string[]; days?: string | string[]; model?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const realm = realmOf(query.data);
  const days = windowOf(query.days);
  const demo = realm === "demo";
  const base = `/o/${org}/b/${brand}/money`;
  const client = await api(base);
  const model = modelOf(query.model);
  const path = { org_id: org, brand_id: brand };
  const [found, compared, campaigns, currency] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/commercial", { params: { path, query: { days, data_realm: realm } } })
      .then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/commercial/compare", {
        params: { path, query: { days, data_realm: realm } },
      })
      .then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/commercial/campaigns", {
        params: { path, query: { days, data_realm: realm, model } },
      })
      .then((r) => data(r, base)),
    defaultCurrency(client, org),
  ]);
  // Payments recorded against payment links are real money, so sample numbers have none.
  // Same days as the numbers above.
  const links = demo
    ? null
    : await client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/payment-links-summary", {
          params: { path, query: { first_day: found.first_day, last_day: found.last_day } },
        })
        .then((r) => data(r, base));
  const words = labels(found, currency);
  // Spend read for only some of the days: said once here, not under every figure divided by it.
  const partly = spendCoverage(found.spend);
  const search = (over: { days?: number; demo?: boolean; model?: string }) => {
    const q = new URLSearchParams();
    if (over.demo ?? demo) q.set("data", "demo");
    q.set("days", String(over.days ?? days));
    const m = over.model ?? model;
    if (m !== "last_touch") q.set("model", m);
    return q.toString();
  };
  const here = (over: { days?: number; demo?: boolean; model?: string }) => `${base}?${search(over)}`;
  return (
    <>
      <PageHeader
        title="Money"
        description="What you spent, what you sold, and what your marketing money brought back. Sales come from your own orders, after refunds, never from ad platforms' counts."
      />
      {/* A container: the figures go to two, then three columns by the card's width, not the window's. */}
      <Card role="region" aria-labelledby="money-window" className="@container mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="money-window" className="font-medium">
            Last {days} days
          </h2>
          {demo ? <Badge tone="warning">Demo data</Badge> : null}
          <nav aria-label="Period" className="mos-segmented">
            {WINDOWS.map((d) =>
              d === days ? (
                <span key={d} aria-current="page">
                  {d} days
                </span>
              ) : (
                <Link key={d} href={here({ days: d })}>
                  {d} days
                </Link>
              ),
            )}
          </nav>
          <Link className="text-sm underline" href={here({ demo: !demo })}>
            {demo ? "Show real numbers" : "Show sample numbers"}
          </Link>
          <a className="text-sm underline" href={`${base}/export?${search({})}`} download data-testid="money-export">
            Download as a spreadsheet (CSV)
          </a>
        </div>
        <p className="text-[0.8125rem] text-fg-muted">{windowLine(found)}. Full days only: today is not counted yet.</p>
        {partly ? (
          <p className="text-[0.8125rem]" data-testid="money-spend-coverage">
            <Badge tone="warning">Part of the days</Badge> {partly} Every figure worked out from ad spend below uses it as it is.
          </p>
        ) : null}

        <div className="grid gap-6 @xl:grid-cols-2 @4xl:grid-cols-3">
          {found.spend.length === 0 ? (
            <div className="flex min-w-0 flex-col gap-1" data-testid="money-spend">
              <span className="text-sm text-fg-muted">Ad spend</span>
              <span className="text-3xl font-semibold text-fg-muted">—</span>
              <span className="text-[0.8125rem]">No ad spend was recorded for these days.</span>
            </div>
          ) : (
            found.spend.map((s) => (
              <div key={s.currency} className="flex min-w-0 flex-col gap-1">
                <Figure label={`Ad spend (${s.currency})`} value={s.value} testId="money-spend" hide={[partly]} />
                <span className="text-[0.8125rem] text-fg-muted">{spendSplit(s)}</span>
              </div>
            ))
          )}
          {found.revenue.length === 0 ? (
            <div className="flex min-w-0 flex-col gap-1" data-testid="money-sales">
              <span className="text-sm text-fg-muted">Sales after refunds</span>
              <span className="text-3xl font-semibold text-fg-muted">—</span>
              <span className="text-[0.8125rem]">No orders in these days.</span>
            </div>
          ) : (
            found.revenue.map((r) => (
              <div key={r.currency} className="flex min-w-0 flex-col gap-1">
                <Figure label={`Sales after refunds (${r.currency})`} value={r.value} testId="money-sales" />
                <span className="text-[0.8125rem] text-fg-muted">
                  {countOf(r.orders, "order")}
                  {r.refunded_minor ? `, ${formatMinor(r.refunded_minor, r.currency)} refunded` : ""}
                </span>
              </div>
            ))
          )}
          {found.ai_cost.length === 0 ? (
            <div className="flex min-w-0 flex-col gap-1" data-testid="money-ai">
              <span className="text-sm text-fg-muted">{words.ai}</span>
              <span className="text-3xl font-semibold text-fg-muted">—</span>
              <span className="text-[0.8125rem]">
                {demo ? "Sample numbers count no AI use: it is real money." : "No AI use was recorded for this brand in these days."}
              </span>
            </div>
          ) : (
            found.ai_cost.map((a) => (
              <div key={a.currency} className="flex min-w-0 flex-col gap-1">
                <Figure label={`${words.ai} (${a.currency})`} value={a.value} testId="money-ai" />
                <span className="text-[0.8125rem] text-fg-muted">{aiLine(a)}</span>
              </div>
            ))
          )}
          <Figure label={words.mer} term="mer" value={found.mer} testId="money-mer" hide={[found.cost_scope_note, partly]} />
          <div className="flex min-w-0 flex-col gap-1">
            <Figure label={words.cac} term="cac" value={found.cac} testId="money-cac" hide={[found.cac_cost_note, partly]} />
            {found.cac_ai ? (
              <Figure label={`${words.cacAi} (${found.cac_ai.currency ?? ""})`} value={found.cac_ai} testId="money-cac-ai" hide={[found.cac_cost_note, partly]} />
            ) : null}
            <span className="text-[0.8125rem] text-fg-muted">Customers: {customersLine(found.customers)}</span>
          </div>
          <Figure label={words.contribution} term="contribution" value={found.contribution} testId="money-contribution" hide={[found.cost_scope_note, partly]} />
        </div>
        <p className="text-[0.8125rem] text-fg-muted">
          {found.cost_scope_note} {found.cac_cost_note}
        </p>
      </Card>

      <MoneyCompared compared={compared} currency={currency} />
      <MoneyByCampaign found={campaigns} modelHref={(m) => here({ model: m })} currency={currency} />

      <Card role="region" aria-labelledby="money-roas" className="mb-4 flex flex-col gap-3">
        <h2 id="money-roas" className="font-medium">
          <GlossaryTerm id="roas">{words.roas}</GlossaryTerm>
        </h2>
        <p className="text-[0.8125rem] text-fg-muted">
          Your own sales credited to the ad channels that spent, divided by what they spent. How an order is credited
          changes the answer, so each way is shown.
        </p>
        <div className="relative overflow-x-auto">
          {/* On phones each way of crediting is one block: its name, the all-ads figure, then each channel. */}
          <table className="w-full text-sm max-sm:block" data-testid="money-roas-table">
            <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted max-sm:hidden">
              <tr>
                <th className="px-3 py-2 font-medium">Credited to</th>
                <th className="px-3 py-2 font-medium">All ads</th>
                <th className="px-3 py-2 font-medium">By channel</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border max-sm:block">
              {found.roas.map((r) => (
                <tr key={r.model} data-testid={`roas-${r.model}`} className="max-sm:block max-sm:py-2">
                  <td className="px-3 py-2 align-top max-sm:block max-sm:px-0 max-sm:py-1">
                    <span title={MODELS.find((m) => m.key === r.model)?.title} className="max-sm:font-medium">
                      {modelName(r.model)}
                    </span>
                    {/* No hover on a phone: the explanation is shown as text there. */}
                    <span className="block text-[0.8125rem] text-fg-muted sm:hidden">
                      {MODELS.find((m) => m.key === r.model)?.title}
                    </span>
                  </td>
                  <td className="px-3 py-2 align-top max-sm:block max-sm:px-0 max-sm:py-1">
                    <Figure label="All ad channels" value={r.value} testId={`roas-${r.model}-all`} hide={[partly]} />
                  </td>
                  <td
                    className={`px-3 py-2 align-top max-sm:block max-sm:px-0 max-sm:py-1 ${r.by_channel.length === 0 ? "max-sm:hidden" : ""}`}
                  >
                    {r.by_channel.length === 0 ? (
                      <span className="text-fg-muted">–</span>
                    ) : (
                      <ul className="flex flex-col gap-2">
                        {r.by_channel.map((c) => (
                          <li key={c.channel}>
                            <Figure label={sourceLabel(c.channel)} value={c.value} testId={`roas-${r.model}-${c.channel}`} hide={[partly]} />
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Payment links are UPI, in rupees: shown to a business in another currency only once it has link payments. */}
      {links && (currency === "INR" || links.links.length > 0) ? (
        <Card role="region" aria-labelledby="money-links" className="mb-4 flex flex-col gap-3">
          <h2 id="money-links" className="font-medium">
            Money from payment links
          </h2>
          <p className="text-[0.8125rem] text-fg-muted">
            {currency === "INR" ? "UPI payments" : "Payments"} recorded against your payment links in these days. They are already inside &ldquo;Sales after
            refunds&rdquo; above, so never add the two.
          </p>
          {links.links.length === 0 ? (
            <p className="text-sm" data-testid="money-links-empty">
              No payment was recorded against a link in these days.{" "}
              <Link className="underline" href={`/o/${org}/b/${brand}/payment-links`}>
                Open Payment links
              </Link>
            </p>
          ) : (
            <>
              <div className="flex min-w-0 flex-col gap-1" data-testid="money-links-total">
                <span className="text-sm text-fg-muted">Received through links</span>
                <MetricValue
                  value={moneyValue(links.received.value, links.received.currency)}
                  status={links.received.status}
                  unit="currency"
                  currency={links.received.currency ?? null}
                  classification={links.received.classification}
                  reason={links.received.reason}
                  size="lg"
                />
                <span className="text-[0.8125rem] text-fg-muted">
                  {count(links.payments)} {links.payments === 1 ? "payment" : "payments"}, recorded by your team · {windowLine(found)}
                </span>
              </div>
              <ul className="flex flex-col gap-1 text-sm" data-testid="money-links-rows">
                {links.links.slice(0, 5).map((l) => (
                  <li key={l.link_id}>
                    <Link className="underline" href={`/o/${org}/b/${brand}/payment-links/${l.link_id}`}>
                      {l.name}
                    </Link>
                    <span className="text-fg-muted">
                      {" "}
                      ({l.code}) · {formatMinor(Number(l.received.value ?? 0), l.received.currency ?? currency)} from{" "}
                      {count(l.payments)} {l.payments === 1 ? "payment" : "payments"}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>
      ) : null}

      <Card role="region" aria-labelledby="money-limits" className="flex flex-col gap-2">
        <h2 id="money-limits" className="font-medium">
          What these numbers leave out
        </h2>
        <ul className="list-disc pl-5 text-[0.8125rem] text-fg-muted">
          {found.limitations.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      </Card>
    </>
  );
}
