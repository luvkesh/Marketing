import { Badge, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Fragment } from "react";

import { BudgetPace } from "@/components/budget-pace";
import { ActionForm } from "@/components/action-form";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data } from "@/lib/api";
import { dateTime, dateTimeIn } from "@/lib/when";
import { actionName } from "@/lib/names";
import { campaignRefName, namesByRef } from "@/lib/ads";
import {
  adChannelLabel,
  budgetMessage,
  countedLine,
  demoCountedMinor,
  demoLine,
  formatDay,
  leftLine,
  otherBrands,
  periodLabel,
  reachedLine,
  RELEASE_REASON,
  replacedShown,
  RESERVATION_STATUS,
  scopeLabel,
  spentCell,
  spentLine,
  stoppedLine,
  usedLine,
  usedPercent,
  windowLabel,
  WHATSAPP,
} from "@/lib/budgets";
import { formatMinor, minorToDecimal } from "@/lib/money";
import { can, canOrgWide, rightsIn } from "@/lib/roles";

import { changeBudget, retireBudget } from "../actions";
import { UsedMeter } from "../used-meter";


export default async function BudgetDetail({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; budget: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand, budget: id } = await params;
  const zone = await brandTimeZone(org, brand);
  const done = budgetMessage((await searchParams).done);
  const list = `/o/${org}/b/${brand}/budgets`;
  const base = `${list}/${id}`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const path = { params: { path: { org_id: org, budget_id: id } } };
  const [me, b, windows, reservations, revisions, brands, members, campaigns] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/budgets/{budget_id}", path).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/budgets/{budget_id}/windows", path).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/budgets/{budget_id}/reservations", path).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/budgets/{budget_id}/revisions", path).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => data(r, base)),
  ]);
  // Budgets belong to the organization; one of another brand opens in its own brand's pages
  // (frame, time zone, campaign and ad-account names). Org-wide ones (no brand) open anywhere.
  if (b.brand_id && b.brand_id !== brand) redirect(`/o/${org}/b/${b.brand_id}/budgets/${id}`);
  // Moments are shown on the brand's clock; when the budget keeps another zone, the page
  // names the brand's so they are not read as the budget's.
  const when = (iso: string) => (b.time_zone === zone ? dateTime(iso, zone) : dateTimeIn(iso, zone));
  const [spend, ownAccounts, stops, ownAdCampaigns] = await Promise.all([
    b.current
      ? client
          .GET("/api/v1/orgs/{org_id}/budgets/{budget_id}/spend", {
            params: { path: { org_id: org, budget_id: id }, query: { window_start: b.current.start } },
          })
          .then((r) => data(r, base))
      : Promise.resolve([]),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/budget-stops", {
        params: { path: { org_id: org }, query: { budget_id: id, limit: 20 } },
      })
      .then((r) => data(r, base)),
    // The brand's paid campaigns, to name the ones made here by their name.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns", {
        params: { path: { org_id: org, brand_id: brand }, query: { limit: 100 } },
      })
      .then((r) => r.data ?? []),
  ]);
  // An org-wide budget counts other brands' campaigns too: their ad accounts and campaigns
  // are read as well, to name them and badge the simulated ones.
  const others = await Promise.all(
    otherBrands(spend, brand).map((other) => {
      const brandPath = { params: { path: { org_id: org, brand_id: other } } };
      return Promise.all([
        client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", brandPath).then((r) => r.data ?? []),
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns", {
            params: { path: { org_id: org, brand_id: other }, query: { limit: 100 } },
          })
          .then((r) => r.data ?? []),
      ]);
    }),
  );
  const accounts = [...ownAccounts, ...others.flatMap(([a]) => a)];
  const adCampaignRows = [...ownAdCampaigns, ...others.flatMap(([, c]) => c)];
  const accountName = (x: string | null) => (x ? accounts.find((a) => a.id === x)?.display_name : undefined);
  const isDemoAccount = (x: string | null) => accounts.some((a) => a.id === x && a.data_realm === "demo");
  const demoCounted = demoCountedMinor(spend, accounts);
  const adCampaigns = namesByRef(adCampaignRows);
  // A launch not yet on the platform has no campaign id: name it by the campaign drafted here.
  const draftedName = (x: string | null | undefined) => (x ? adCampaignRows.find((c) => c.id === x)?.name : undefined);
  const rights = rightsIn(me, org);
  const active = b.status === "active";
  // A whole-organization budget changes only for someone with every brand (all_brands_required).
  const orgWide = b.brand_id === null;
  const canChange =
    active && (orgWide ? canOrgWide(me, org, "governance.manage") : can(rights, "governance.manage"));
  const isOwner = orgWide ? canOrgWide(me, org, "budget.manage") : can(rights, "budget.manage");
  const brandName = (x: string) => brands.find((v) => v.id === x)?.name;
  const campaignName = (x: string) => campaigns.find((c) => c.id === x)?.name;
  const person = (x: string) => {
    const m = members.find((v) => v.user_id === x);
    return m ? (m.name ?? m.email) : "A former member";
  };
  const money = (minor: number) => formatMinor(minor, b.currency);

  return (
    <>
      <PageHeader title={b.name} description={`${scopeLabel(b, brandName, campaignName)}. ${periodLabel(b)}.`} />
      <div className="flex max-w-4xl flex-col gap-4">
        <p className="text-[0.8125rem]">
          <Link className="text-accent hover:underline" href={list}>
            All budgets
          </Link>
        </p>
        {done ? <InlineAlert tone="success" title={done} /> : null}
        <Card role="region" aria-label="Budget" className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={active ? "success" : "neutral"}>{active ? "Active" : "Retired"}</Badge>
            <Badge tone={b.hard ? "danger" : "warning"}>{b.hard ? "Hard" : "Soft"}</Badge>
            {b.protected ? <Badge tone="info">Protected</Badge> : null}
          </div>
          <dl className="grid gap-x-4 gap-y-1 text-[0.8125rem] sm:grid-cols-[9rem_1fr]">
            <dt className="text-fg-muted">Limit</dt>
            <dd>
              {money(b.limit_minor)} {b.period === "total" ? "in total" : `per ${b.period}`}
            </dd>
            <dt className="text-fg-muted">Time zone</dt>
            <dd>{b.time_zone}</dd>
            <dt className="text-fg-muted">When reached</dt>
            <dd>{b.hard ? "Nothing passes it." : "A spend that passes it waits for an approval."}</dd>
            <dt className="text-fg-muted">Made by</dt>
            <dd>
              {person(b.created_by)}, {when(b.created_at)}
            </dd>
            {b.retired_at && b.retired_by ? (
              <>
                <dt className="text-fg-muted">Retired by</dt>
                <dd>
                  {person(b.retired_by)}, {when(b.retired_at)}
                </dd>
              </>
            ) : null}
          </dl>
          {b.current ? (
            <div className="flex flex-col gap-1 text-sm">
              <span className="text-[0.8125rem] text-fg-muted">Now: {windowLabel(b.current)}</span>
              <UsedMeter label={`${b.name} used`} percent={usedPercent(b.current)} />
              <span>
                {usedLine(b.current, b.currency)}. {leftLine(b.current, b.currency)}.
              </span>
              <span className="text-[0.8125rem] text-fg-muted">{spentLine(b.current, b.currency, b.channel)}.</span>
              {demoCounted > 0 ? (
                <span className="flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-muted" data-testid="budget-demo">
                  <Badge tone="warning">Demo data</Badge>
                  {demoLine(demoCounted, b.currency)}
                </span>
              ) : null}
<BudgetPace budget={b} />
            </div>
          ) : null}
        </Card>

        {stops.length > 0 ? (
          <Card role="region" aria-labelledby="stops-title" className="flex flex-col gap-3">
            <h2 id="stops-title" className="font-medium">
              Reached by spend
            </h2>
            <p className="text-[0.8125rem] text-fg-muted">
              When the spending the ad platforms report reaches this hard limit, its running campaigns are paused. They stay
              paused until your Super Admin raises the limit or the period ends, and you then resume each one.
            </p>
            <ul className="flex flex-col gap-2" data-testid="budget-stops">
              {stops.map((s) => (
                <li key={s.id} className="flex flex-col gap-1 border-b border-border pb-2 text-sm last:border-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={s.in_force ? "danger" : "neutral"}>{s.in_force ? "Campaigns held" : "Lifted"}</Badge>
                    {s.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                    <span className="text-[0.8125rem] text-fg-muted">
                      {windowLabel({ start: s.window_start, end: s.window_end })}, reached {when(s.reached_at)}
                    </span>
                  </div>
                  <span>{reachedLine(s)}.</span>
                  <span>{stoppedLine(s)}</span>
                  {s.in_force ? null : (
                    <span className="text-[0.8125rem] text-fg-muted">The budget changed since: its campaigns may resume.</span>
                  )}
                </li>
              ))}
            </ul>
          </Card>
        ) : null}

        <Card role="region" aria-label="By period" className="p-0">
          <h2 className="px-4 pt-4 font-medium">By period</h2>
          <Disclosure className="px-4 pb-2" label="What these columns mean" openLabel="Hide what these columns mean">
            <p className="mt-2 text-[0.8125rem] text-fg-muted">
              Set aside, ran: set aside by things that ran. Set aside: kept back for things that have not run yet. Money
              set aside that is no longer needed goes back, and an old hold counts nothing. Spent: what the ad platforms
              report, an estimate until they stop changing the day. Used: what counts against the limit, as in the
              summary above; each campaign counts the larger of what was set aside for it and what it spent.
            </p>
          </Disclosure>
          {windows.length === 0 ? (
            <div className="p-4">
              <EmptyState title="No periods to show" />
            </div>
          ) : (
            // On a phone each period is a short list of label and value pairs (mos-table-stack),
            // so Used and Left are never off the edge; wider, it scrolls with an edge hint.
            <div className="mos-table-scroll">
              <table className="mos-table-stack w-full text-sm">
                <thead className="border-y border-border text-left text-[0.8125rem] text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">Period</th>
                    <th className="px-4 py-2 text-right font-medium">Set aside, ran</th>
                    <th className="px-4 py-2 text-right font-medium">Set aside</th>
                    <th className="px-4 py-2 text-right font-medium">Spent</th>
                    <th className="px-4 py-2 text-right font-medium">Used</th>
                    <th className="px-4 py-2 text-right font-medium">Left</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {windows.map((w) => (
                    <tr key={w.start}>
                      <td className="px-4 py-2">{windowLabel(w)}</td>
                      <td data-label="Set aside, ran" className="px-4 py-2 text-right tabular-nums">{money(w.committed_minor)}</td>
                      <td data-label="Set aside" className="px-4 py-2 text-right tabular-nums">{money(w.held_minor)}</td>
                      <td data-label="Spent" className="px-4 py-2 text-right tabular-nums">
                        <span>
                          {spentCell(w, b.currency, b.channel)}
                          {w.estimated_minor > 0 ? <span className="block text-[0.75rem] text-fg-muted">not all confirmed</span> : null}
                        </span>
                      </td>
                      <td data-label="Used" className="px-4 py-2 text-right tabular-nums">{money(w.used_minor)}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{leftLine(w, b.currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        {/* A WhatsApp budget (t4-16) counts message charges, not ad campaigns. */}
        {b.current && b.channel !== WHATSAPP ? (
          <Card role="region" aria-label="Ad campaigns" className="flex flex-col gap-3">
            <h2 className="font-medium">Ad campaigns, {windowLabel(b.current)}</h2>
            {spend.length === 0 ? (
              <EmptyState title="No ad campaign has set aside or spent anything in this period" />
            ) : (
              <ul className="flex flex-col gap-2 text-sm">
                {spend.map((c, i) => (
                  <li
                    key={c.campaign_ref ?? `${c.waiting_launch ? "waiting" : "hidden"}-${i}`}
                    className="flex flex-col gap-1 border-b border-border pb-2 last:border-0"
                  >
                    <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <span className="tabular-nums font-medium">{money(c.counted_minor)}</span>
                      <span>
                        {c.campaign_ref
                          ? adCampaigns.get(c.campaign_ref) ?? `${adChannelLabel(c.channel)} ${campaignRefName(c.campaign_ref, adCampaigns)}`
                          : c.waiting_launch && c.brand_id
                            ? `${draftedName(c.ad_campaign_id) ?? `A ${adChannelLabel(c.channel)} campaign`}, waiting to launch`
                            : "A campaign in another brand"}
                      </span>
                      {accountName(c.integration_account_id) ? (
                        <span className="text-[0.8125rem] text-fg-muted">{accountName(c.integration_account_id)}</span>
                      ) : null}
                      {c.reserved_minor === 0 ? <Badge tone="warning">Nothing set aside</Badge> : null}
                      {isDemoAccount(c.integration_account_id) ? <Badge tone="warning">Demo data</Badge> : null}
                    </span>
                    <span className="text-[0.8125rem] text-fg-muted">
                      {countedLine(c, b.currency)}. {spentLine(c, b.currency)}
                      {c.last_read_at ? `, read ${when(c.last_read_at)}` : ""}.
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        ) : null}

        <Card role="region" aria-label="Money set aside" className="flex flex-col gap-3">
          <h2 className="font-medium">Money set aside</h2>
          {reservations.length === 0 ? (
            <EmptyState title="Nothing is held against this budget yet" />
          ) : (
            <ul className="flex flex-col gap-2 text-sm">
              {reservations.map((r) => {
                // A row a later budget change replaced shows what it still counts, as settled rows do.
                const replaced = replacedShown(r);
                const status = replaced ?? RESERVATION_STATUS[r.status];
                const settled = r.settled_minor != null && r.status !== "released";
                const counted = replaced?.counted ?? (settled ? r.settled_minor : null);
                return (
                  <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border pb-2 last:border-0">
                    {counted != null ? (
                      <span className="tabular-nums font-medium" title={`Held ${formatMinor(r.amount_minor, r.currency)} at first`}>
                        {formatMinor(counted, r.currency)}{" "}
                        <s className="font-normal text-fg-muted">{formatMinor(r.amount_minor, r.currency)}</s>
                      </span>
                    ) : (
                      <span className="tabular-nums font-medium">{formatMinor(r.amount_minor, r.currency)}</span>
                    )}
                    <Badge tone={status.tone}>{status.label}</Badge>
                    {settled && replaced?.counted == null ? (
                      <Badge tone="info">Lowered to what can still be charged</Badge>
                    ) : null}
                    <span>{r.action_type ? actionName(r.action_type) : "A request in another brand"}</span>
                    {r.over_soft ? <Badge tone="warning">Over a soft limit</Badge> : null}
                    <span className="text-[0.8125rem] text-fg-muted">
                      {windowLabel({ start: r.window_start, end: r.window_end })}
                      {r.status === "held" ? `, held until ${when(r.expires_at)}` : ""}
                      {r.status === "released" && r.release_reason
                        ? `, released: ${RELEASE_REASON[r.release_reason] ?? r.release_reason}`
                        : ""}
                      {r.replaces_from
                        ? `, a budget change: what was set aside for the campaign earlier counts only before ${formatDay(r.replaces_from)}${r.applied_at ? "" : " once it runs"}`
                        : ""}
                      {replaced?.line ?? ""}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        {canChange ? (
          <Card role="region" aria-label="Change the budget" className="flex flex-col gap-3">
            <h2 className="font-medium">Change the budget</h2>
            <p className="text-[0.8125rem] text-fg-muted">
              Lowering the limit, making it hard or protecting it applies at once.{" "}
              {isOwner
                ? "Raising the limit, making it soft or taking its protection off asks you to confirm a second factor, unless you confirmed one in the last 5 minutes."
                : "Only your Super Admin can raise the limit, make it soft or take its protection off."}
            </p>
            <ActionForm
              action={changeBudget.bind(null, org, brand, { id: b.id, currency: b.currency, version: b.version })}
              submitLabel="Save changes"
              className="flex flex-col gap-3"
            >
              <input type="hidden" name="version" value={b.version} />
              {/* Keyed on the version: after a save every field shows the saved budget ("61000.00", not
                  the "61000" typed) and the note starts empty, so it is not saved again with the next change. */}
              <Fragment key={b.version}>
              {/* The fields have their own grid: the form's messages go above it, not into a cell. */}
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id="name" label="Name">
                  <Input id="name" name="name" defaultValue={b.name} maxLength={120} required />
                </Field>
                <Field id="limit" label={`Limit (${b.currency})`}>
                  <Input id="limit" name="limit" defaultValue={minorToDecimal(b.limit_minor, b.currency)} inputMode="decimal" required />
                </Field>
                <Field id="hard" label="When it is reached">
                  <Select id="hard" name="hard" defaultValue={b.hard ? "hard" : "soft"}>
                    <option value="hard">Hard: nothing passes it</option>
                    <option value="soft">Soft: going over needs someone to approve</option>
                  </Select>
                </Field>
                <label className="flex items-start gap-2 self-end text-sm">
                  <input type="checkbox" name="protected" defaultChecked={b.protected} className="mt-1" />
                  <span>Protected: its money is not moved to other budgets</span>
                </label>
                <div className="sm:col-span-2">
                  <Field id="note" label="Note (optional)">
                    <Textarea id="note" name="note" maxLength={500} rows={2} />
                  </Field>
                </div>
              </div>
              </Fragment>
            </ActionForm>
          </Card>
        ) : null}

        {active && isOwner ? (
          <Card role="region" aria-label="Retire the budget" className="flex flex-col gap-3">
            <h2 className="font-medium">Retire the budget</h2>
            <p className="text-[0.8125rem] text-fg-muted">
              A retired budget limits nothing. Spending it covered needs another budget in {b.currency}, or it is stopped. You
              confirm it&apos;s you first.
            </p>
            <ActionForm action={retireBudget.bind(null, org, brand, b.id)} submitLabel="Retire budget" variant="danger">
              <input type="hidden" name="version" value={b.version} />
              <Field id="retire-note" label="Note (optional)">
                <Input id="retire-note" name="note" maxLength={500} />
              </Field>
            </ActionForm>
          </Card>
        ) : null}

        <Card role="region" aria-label="History" className="flex flex-col gap-3">
          <h2 className="font-medium">History</h2>
          <ol className="flex flex-col gap-2 text-sm">
            {[...revisions].reverse().map((r) => (
              <li key={r.version} className="flex flex-col gap-0.5 border-b border-border pb-2 last:border-0">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">Version {r.version}</span>
                  <span>
                    {r.name}: {money(r.limit_minor)}, {r.hard ? "hard" : "soft"}
                    {r.protected ? ", protected" : ""}
                    {r.status === "retired" ? ", retired" : ""}
                  </span>
                  {r.loosened && r.version > 1 ? <Badge tone="warning">Loosened</Badge> : null}
                </span>
                <span className="text-[0.8125rem] text-fg-muted">
                  {person(r.changed_by)}, {when(r.created_at)}
                  {r.note ? `: ${r.note}` : ""}
                </span>
              </li>
            ))}
          </ol>
        </Card>
      </div>
    </>
  );
}
