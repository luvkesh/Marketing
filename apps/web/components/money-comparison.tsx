import { Badge } from "@mos/ui";
import Link from "next/link";

import { ChangeBadge } from "@/components/change-badge";
import { FigureValue, KindNote, PairBars, WasLine } from "@/components/figure";
import { modelName, symbolOf, windowLine } from "@/lib/commercial";
import {
  campaignName,
  channelsLine,
  creditBlocked,
  currenciesOf,
  plainReason,
  rowLabel,
  type CampaignLine,
  type CampaignMoney,
  type Compared,
  type CompareRow,
} from "@/lib/comparisons";
import { formatMetric } from "@/lib/metrics";
import { MODELS, modelMeaning } from "@/lib/sales";

const HUE: Record<CompareRow["kind"], string> = {
  sales: "3",
  orders: "3",
  spend: "1",
  ai: "5",
  mer: "0",
  roas: "0",
  cac: "2",
  contribution: "4",
};
const MARK: Record<CompareRow["kind"], string> = {
  sales: "$",
  orders: "#",
  spend: "↗",
  ai: "✦",
  mer: "×",
  roas: "×",
  cac: "☺",
  contribution: "=",
};

const short = (v: { status: string; value?: string | null; unit: string; currency?: string | null }) =>
  v.status === "ok" && v.value != null ? formatMetric(v.value, v.unit, v.currency ?? null) : "—";

/**
 * Every money figure for this window against the window before, the Apple Card way: sales large
 * on the headline card with two bars, then the other figures as an activity list.
 */
export function MoneyCompared({ compared, currency }: { compared: Compared; currency: string }) {
  const currencies = currenciesOf(compared.rows);
  const hero = compared.rows.find((r) => r.kind === "sales");
  const rest = compared.rows.filter((r) => r !== hero);
  return (
    <section aria-labelledby="money-compared" className="mb-8 flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-3">
          <h2 id="money-compared" className="text-2xl font-semibold tracking-tight">
            Compared with the {compared.days} days before
          </h2>
          {compared.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        <p className="text-[0.8125rem] text-fg-muted">
          {windowLine(compared)} against{" "}
          {windowLine({ first_day: compared.before_first_day, last_day: compared.before_last_day, time_zone: compared.time_zone })}.
          Ad spend going up or down is not marked good or bad: it can be the plan.
        </p>
      </div>
      <div className="grid items-start gap-4 @[52rem]/main:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        {hero ? (
          <article className="mos-card-hero flex flex-col gap-3 @[52rem]/main:sticky @[52rem]/main:top-20" data-testid={`compare-${hero.key}`} aria-label={rowLabel(hero, currencies, currency)}>
            <h3 className="mos-figure-label">{rowLabel(hero, currencies, currency)}</h3>
            <FigureValue v={hero.now} />
            <WasLine c={hero} days={compared.days} />
            <PairBars now={hero.now} before={hero.before} label={`Sales in the last ${compared.days} days against the ${compared.days} days before`} />
            <KindNote v={hero.now} />
          </article>
        ) : (
          <div className="mos-card-hero flex flex-col gap-2">
            <h3 className="mos-figure-label">Sales after refunds</h3>
            <span className="mos-figure-value">—</span>
            <span className="text-[0.8125rem] text-fg-muted">No orders from your own shop in either period.</span>
          </div>
        )}
        <ul className="mos-ledger" data-testid="money-compared-table" aria-label="The other figures">
          {rest.map((r) => (
            <li key={r.key} className="mos-ledger-row" data-testid={`compare-${r.key}`}>
              <span className="mos-ledger-mark" data-hue={HUE[r.kind]} aria-hidden="true">
                {(r.kind === "sales" || r.kind === "spend") && r.currency ? symbolOf(r.currency) : MARK[r.kind]}
              </span>
              <span className="flex min-w-0 flex-col">
                <span className="mos-ledger-name">{rowLabel(r, currencies, currency)}</span>
                <span className="mos-ledger-note">
                  {r.now.status === "ok"
                    ? r.before.status === "ok"
                      ? `from ${short(r.before)}`
                      : `no number for the ${compared.days} days before`
                    : plainReason(r.now.reason)}
                </span>
              </span>
              <span className="flex flex-col items-end gap-1">
                <FigureValue v={r.now} className="mos-ledger-amount" />
                <ChangeBadge change={r.change} movement={r.movement} better={r.better} />
              </span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

function CampaignRow({ l, sign }: { l: CampaignLine; sign: string }) {
  const name = campaignName(l);
  const parts = [`Spent ${short(l.spend)}`];
  if (l.campaign_id) parts.push(`sold ${short(l.sales)}`, `${short(l.roas)} for every ${sign}1`);
  return (
    <li className="mos-ledger-row" data-testid="campaign-line">
      <span className="mos-ledger-mark" data-hue={l.campaign_id ? String((name.charCodeAt(0) % 4) + 1) : "5"} aria-hidden="true">
        {l.campaign_id ? name.charAt(0).toUpperCase() : "–"}
      </span>
      <span className="flex min-w-0 flex-col">
        <span className="mos-ledger-name">{name}</span>
        <span className="mos-ledger-note">
          {channelsLine(l)} · {l.orders} {l.orders === 1 ? "order" : "orders"} credited · {l.currency}
        </span>
        <span className="mos-ledger-note">{l.campaign_id ? parts.join(" · ") : plainReason(l.sales.reason)}</span>
      </span>
      <span className="flex flex-col items-end gap-0.5 text-right" data-testid="campaign-profit">
        {l.campaign_id ? (
          <>
            <FigureValue v={l.profit} className="mos-ledger-amount" />
            <span className="mos-ledger-note">{l.profit.status === "ok" ? "profit after ads" : plainReason(l.profit.reason)}</span>
          </>
        ) : (
          <>
            <FigureValue v={l.spend} className="mos-ledger-amount" />
            <span className="mos-ledger-note" title={l.sales.reason ?? undefined}>
              spent, no sales credited
            </span>
          </>
        )}
        <KindNote v={l.spend} />
      </span>
    </li>
  );
}

/** Each campaign's profit after ad spend, with what it spent and the sales credited to it. */
export function MoneyByCampaign({
  found,
  modelHref,
  currency,
}: {
  found: CampaignMoney;
  modelHref: (model: string) => string;
  currency: string;
}) {
  const sign = symbolOf(found.lines[0]?.currency ?? currency);
  // This way of crediting cannot credit sales in these days: said on its own, not mixed into the notes.
  const blocked = creditBlocked(found);
  return (
    <section aria-labelledby="money-campaigns" className="mb-8 flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-3">
            <h2 id="money-campaigns" className="text-2xl font-semibold tracking-tight">
              Profit by campaign
            </h2>
            {found.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          </div>
          <p className="max-w-2xl text-[0.8125rem] text-fg-muted">
            Sales are credited to a campaign from the visits tagged with it ({modelName(found.model).toLowerCase()}, visits up
            to {found.lookback_days} days before each order). {found.notes.filter((n) => n !== blocked).join(" ")}
          </p>
          {blocked ? (
            <p className="max-w-2xl text-[0.8125rem]" data-testid="money-campaigns-blocked">
              {blocked}
            </p>
          ) : null}
        </div>
        <div className="flex max-w-sm flex-col gap-1">
          <nav aria-label="How sales are credited" className="mos-segmented">
            {MODELS.map((m) =>
              m.key === found.model ? (
                <span key={m.key} aria-current="page" title={m.title}>
                  {m.label}
                </span>
              ) : (
                // The fragment keeps the reader at this switcher instead of the top of the page.
                <Link key={m.key} href={`${modelHref(m.key)}#money-campaigns`} title={m.title}>
                  {m.label}
                </Link>
              ),
            )}
          </nav>
          {/* The chosen model's meaning as text, not only a hover title. */}
          {modelMeaning(found.model) ? (
            <p className="text-[0.8125rem] text-fg-muted" data-testid="money-model-meaning">
              {modelMeaning(found.model)}
            </p>
          ) : null}
        </div>
      </div>
      {found.lines.length === 0 ? (
        <p className="mos-figure text-sm text-fg-muted" data-testid="money-campaigns-empty">
          {blocked
            ? "No campaign spent on ads in these days, and no sale can be credited to one this way."
            : "No campaign spent on ads or was credited with a sale in these days."}
        </p>
      ) : (
        <ul className="mos-ledger" data-testid="money-campaigns-table" aria-label="Campaigns">
          {found.lines.map((l) => (
            <CampaignRow key={`${l.campaign_id ?? "none"}-${l.currency}`} l={l} sign={sign} />
          ))}
        </ul>
      )}
    </section>
  );
}
