import { Badge, Card } from "@mos/ui";
import Link from "next/link";

import { ChangeBadge } from "@/components/change-badge";
import { MetricValue } from "@/components/metric-value";
import type { Value } from "@/lib/commercial";
import { modelName, symbolOf, windowLine } from "@/lib/commercial";
import {
  campaignName,
  channelsLine,
  currenciesOf,
  rowLabel,
  type CampaignMoney,
  type Compared,
} from "@/lib/comparisons";
import { MODELS } from "@/lib/sales";

function Cell({ v, testId }: { v: Value; testId?: string }) {
  return (
    <div className="flex flex-col gap-0.5" data-testid={testId}>
      <MetricValue
        value={v.value}
        status={v.status}
        unit={v.unit}
        currency={v.currency ?? null}
        classification={v.classification}
        reason={v.reason}
        provisional={v.provisional}
      />
      {v.status !== "ok" ? <span className="text-[13px] text-fg-muted">{v.reason}</span> : null}
    </div>
  );
}

/** Every money figure for this window beside the same figure for the window before. */
export function MoneyCompared({ compared }: { compared: Compared }) {
  const currencies = currenciesOf(compared.rows);
  return (
    <Card role="region" aria-labelledby="money-compared" className="mb-4 flex flex-col gap-3">
      <h2 id="money-compared" className="font-medium">
        Compared with the {compared.days} days before
      </h2>
      <p className="text-[13px] text-fg-muted">
        {windowLine(compared)} against{" "}
        {windowLine({
          first_day: compared.before_first_day,
          last_day: compared.before_last_day,
          time_zone: compared.time_zone,
        })}
        . Ad spend going up or down is not marked good or bad: it can be the plan.
      </p>
      <div className="relative overflow-x-auto">
        <table className="w-full text-sm" data-testid="money-compared-table">
          <thead className="border-b border-border text-left text-[13px] text-fg-muted">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">
                Figure
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                Last {compared.days} days
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                The {compared.days} days before
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                Change
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {compared.rows.map((r) => (
              <tr key={r.key} data-testid={`compare-${r.key}`}>
                <th scope="row" className="px-3 py-2 text-left align-top font-normal">
                  {rowLabel(r, currencies)}
                </th>
                <td className="px-3 py-2 align-top">
                  <Cell v={r.now} />
                </td>
                <td className="px-3 py-2 align-top">
                  <Cell v={r.before} />
                </td>
                <td className="px-3 py-2 align-top">
                  <ChangeBadge change={r.change} movement={r.movement} better={r.better} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** Each campaign's ad spend, the sales credited to it, the return and the profit after ads. */
export function MoneyByCampaign({ found, modelHref }: { found: CampaignMoney; modelHref: (model: string) => string }) {
  return (
    <Card role="region" aria-labelledby="money-campaigns" className="mb-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="money-campaigns" className="font-medium">
          Profit by campaign
        </h2>
        {found.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        <nav aria-label="How sales are credited" className="flex flex-wrap gap-3 text-sm">
          {MODELS.map((m) =>
            m.key === found.model ? (
              <span key={m.key} className="font-medium" aria-current="page" title={m.title}>
                {m.label}
              </span>
            ) : (
              <Link key={m.key} className="underline" href={modelHref(m.key)} title={m.title}>
                {m.label}
              </Link>
            ),
          )}
        </nav>
      </div>
      <p className="text-[13px] text-fg-muted">
        Sales are credited to a campaign from the visits tagged with it ({modelName(found.model).toLowerCase()}, visits
        up to {found.lookback_days} days before each order). {found.notes.join(" ")}
      </p>
      {found.lines.length === 0 ? (
        <p className="text-sm text-fg-muted" data-testid="money-campaigns-empty">
          No campaign spent on ads or was credited with a sale in these days.
        </p>
      ) : (
        <div className="relative overflow-x-auto">
          <table className="w-full text-sm" data-testid="money-campaigns-table">
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">
                  Campaign
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Ad spend
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Sales credited
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Sales for every {symbolOf(found.lines[0]?.currency ?? "INR")}1 spent on ads
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Profit after ad spend
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {found.lines.map((l) => (
                <tr key={`${l.campaign_id ?? "none"}-${l.currency}`} data-testid="campaign-line">
                  <th scope="row" className="px-3 py-2 text-left align-top font-normal">
                    {campaignName(l)}
                    <span className="block text-[13px] text-fg-muted">
                      {channelsLine(l)} · {l.orders} {l.orders === 1 ? "order" : "orders"} credited · {l.currency}
                    </span>
                  </th>
                  <td className="px-3 py-2 align-top">
                    <Cell v={l.spend} />
                  </td>
                  {l.campaign_id ? (
                    <>
                      <td className="px-3 py-2 align-top">
                        <Cell v={l.sales} />
                      </td>
                      <td className="px-3 py-2 align-top">
                        <Cell v={l.roas} />
                      </td>
                      <td className="px-3 py-2 align-top">
                        <Cell v={l.profit} testId="campaign-profit" />
                      </td>
                    </>
                  ) : (
                    // Said once for the three: no sale is ever credited to ads in no campaign.
                    <td colSpan={3} className="px-3 py-2 align-top text-[13px] text-fg-muted" data-testid="campaign-profit">
                      {l.sales.reason}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
