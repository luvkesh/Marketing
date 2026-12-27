import type { ReactNode } from "react";

import { Badge, Button, Card, InlineAlert, PageHeader } from "@mos/ui";

import { Art } from "@/components/art";
import { api, data, ownRoles } from "@/lib/api";
import type { ArtName } from "@/lib/art";
import { brandTimeZone } from "@/lib/brand-time";
import { affordLine, creditsText, entryLine, grantLabel, leftShare, priceRows, lastUseDay } from "@/lib/credits";
import { LIMIT_HINT, LIMIT_LABEL, usageText, usedShare } from "@/lib/plan";
import { headerButton } from "@/lib/plan-choices";
import { can, canOrgWide, rightsIn, roleIn, whoCan } from "@/lib/roles";

import { UsedMeter } from "../budgets/used-meter";
import { PlanChoices } from "./plan-choices";
import { count } from "@/lib/numbers";
import { aiCurrencyNote, unmeteredText } from "@/lib/plan";
import { dateOnly } from "@/lib/when";

// The plan's month is a UTC month, so its dates are UTC days; credits are dated on the
// brand's own clock.
const utcDay = (iso: string) => dateOnly(iso, "UTC");

/** A big rounded tile with a 3D picture, as on Home. */
function Tile({ label, art, children }: { label: string; art: ArtName; children: ReactNode }) {
  return (
    <Card role="region" aria-label={label} className="flex flex-col gap-3">
      <p className="flex items-center gap-2.5 text-[13px] font-medium text-fg-muted">
        <Art name={art} size={48} eager className="size-12 drop-shadow-md" />
        {label}
      </p>
      <div className="flex-1">{children}</div>
    </Card>
  );
}

export default async function PlanPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ choose?: string }>;
}) {
  const { org, brand } = await params;
  const { choose } = await searchParams;
  const base = `/o/${org}/b/${brand}/plan`;
  const client = await api(base);
  const plan = await client
    .GET("/api/v1/orgs/{org_id}/plan", { params: { path: { org_id: org } } })
    .then((r) => data(r, base));
  // The credits are an extra on this page: when they cannot be read, the limits still show.
  const credits = await client
    .GET("/api/v1/orgs/{org_id}/credits", { params: { path: { org_id: org } } })
    .then((r) => r.data ?? null)
    .catch(() => null);
  // The plans to move to are an extra too: without them the page still shows the plan.
  const choices = await client
    .GET("/api/v1/orgs/{org_id}/plan/choices", { params: { path: { org_id: org } } })
    .then((r) => r.data ?? null)
    .catch(() => null);
  const zone = await brandTimeZone(org, brand);
  const day = (iso: string) => dateOnly(iso, zone);
  const me = await client
    .GET("/api/v1/me")
    .then((r) => r.data ?? null)
    .catch(() => null);
  // The plan is the whole business's: not for someone limited to some brands (t2-10).
  const canAsk = me ? canOrgWide(me, org, "org.update") : false;
  const limitedAsker = me ? can(rightsIn(me, org), "org.update") && !canAsk : false;
  // Who asks, named from the rights (the business's own roles too), for those who may not.
  const askers = whoCan("org.update", { roles: await ownRoles(client, org), ...(me ? { reader: roleIn(me, org) } : {}) });
  const notAsking = limitedAsker
    ? "The plan is the whole business's, so someone who works on every brand asks to change it."
    : `${askers} can ask to change it.`;
  const left = credits ? leftShare(credits.grants) : null;
  const reached = plan.limits.filter((l) => l.reached);
  const since = plan.since ? day(plan.since) : null;

  return (
    <>
      <PageHeader
        title="Plan & usage"
        description="What your plan allows and how much you use now. Limits apply to new work only; nothing you already have is removed."
      />
      <div className="flex max-w-3xl flex-col gap-4">
        <Card role="region" aria-label="Your plan" className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-medium">{plan.name}</h2>
            <p className="text-[13px] text-fg-muted">
              {since ? `Since ${since}.` : "The standard plan, until you choose another."}{" "}
              {!choices
                ? "To change plans, contact your provider."
                : canAsk
                  ? "To change it, pick a plan below."
                  : notAsking}
            </p>
          </div>
          {choices ? (
            <Button asChild>
              <a href="#change-plan">{headerButton(choices.plans, canAsk)}</a>
            </Button>
          ) : null}
        </Card>
        {credits?.metered ? (
          <>
            <div className="grid gap-4 md:grid-cols-2">
              <Tile label="Credits left" art="coins">
                <p className="text-4xl font-semibold tabular-nums">{count(credits.balance)}</p>
                <p className="text-[13px] text-fg-muted">
                  {credits.balance > 0
                    ? affordLine(credits.balance, credits.prices)
                    : "New AI work waits until credits are added or the next month starts."}
                </p>
                {left !== null ? (
                  <div className="mt-3">
                    <UsedMeter label="Credits used" percent={100 - left} />
                  </div>
                ) : null}
              </Tile>
              <Tile label="Where they come from" art="gift">
                {credits.grants.length === 0 ? (
                  <p className="text-sm text-fg-muted">No credits yet.</p>
                ) : (
                  <ul className="flex flex-col gap-2 text-sm">
                    {credits.grants.map((g, i) => (
                      <li key={i} className="flex flex-col">
                        <span className="flex items-baseline justify-between gap-2">
                          <span className="font-medium">{grantLabel(g)}</span>
                          <span className="whitespace-nowrap tabular-nums">
                            {count(g.left)} of {count(g.credits)}
                          </span>
                        </span>
                        <span className="text-[13px] text-fg-muted">
                          {g.expires_at ? `Use by ${lastUseDay(g.expires_at, zone)}.` : "No end date."}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </Tile>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <Tile label="What things cost" art="receipt">
                <ul className="flex flex-col gap-1.5 text-sm">
                  {priceRows(credits.prices).map((r) => (
                    <li key={r.action} className="flex items-baseline justify-between gap-2">
                      <span>{r.label}</span>
                      <span className="whitespace-nowrap tabular-nums text-fg-muted">{creditsText(r.credits)}</span>
                    </li>
                  ))}
                </ul>
                <p className="mt-2 text-[13px] text-fg-muted">
                  Publishing and reading results are free. Work that fails gives its credits back.
                </p>
              </Tile>
              <Tile label="Latest activity" art="history">
                {credits.recent.length === 0 ? (
                  <p className="text-sm text-fg-muted">Nothing has used credits yet.</p>
                ) : (
                  <ul className="flex flex-col gap-1.5 text-sm">
                    {credits.recent.slice(0, 8).map((e, i) => {
                      const line = entryLine(e);
                      return (
                        <li key={i} className="flex items-baseline justify-between gap-2">
                          <span>
                            {line.label}{" "}
                            <span className="whitespace-nowrap text-[13px] text-fg-muted">{day(e.created_at)}</span>
                          </span>
                          <span className={`whitespace-nowrap tabular-nums ${line.added ? "text-success" : ""}`}>
                            {line.amount}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </Tile>
            </div>
          </>
        ) : null}
        {credits && !credits.metered ? (
          <p className="text-[13px] text-fg-muted">{unmeteredText(plan.key === "unlimited" && !plan.since)}</p>
        ) : null}
        {reached.length > 0 ? (
          <InlineAlert tone="warning" title="A limit is reached">
            {reached.map((l) => LIMIT_LABEL[l.limit]).join(", ")}: new work of this kind waits until there is room
            again{reached.some((l) => l.limit.endsWith("month")) ? " or the month ends" : ""}.
          </InlineAlert>
        ) : null}
        <Card role="region" aria-label="Limits" className="p-0">
          <ul className="divide-y divide-border">
            {plan.limits.map((l) => {
              const share = usedShare(l);
              return (
                <li key={l.limit} className="flex flex-col gap-1 px-4 py-3 text-sm">
                  <span className="flex items-center justify-between gap-2">
                    <span className="font-medium">{LIMIT_LABEL[l.limit]}</span>
                    {l.reached ? <Badge tone="danger">Limit reached</Badge> : null}
                  </span>
                  <span>{usageText(l, plan.ai_currency)}</span>
                  {share !== null ? <UsedMeter label={`${LIMIT_LABEL[l.limit]} used`} percent={share} /> : null}
                  <span className="text-[13px] text-fg-muted">
                    {LIMIT_HINT[l.limit]}
                    {l.limit === "ai_spend_month_minor" ? ` ${aiCurrencyNote(plan.ai_currency)}` : ""}
                  </span>
                </li>
              );
            })}
          </ul>
        </Card>
        <p className="text-[13px] text-fg-muted">
          Monthly limits start again on {utcDay(plan.month_resets_at)}{" "}
          (UTC). Counts are measured from what the app has recorded.
        </p>
        {choices ? (
          <PlanChoices org={org} brand={brand} choices={choices} canAsk={canAsk} notAsking={notAsking} choose={choose} usage={plan.limits} />
        ) : null}
      </div>
    </>
  );
}
