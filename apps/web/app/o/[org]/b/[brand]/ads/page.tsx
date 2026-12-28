import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { ChannelTile } from "@/components/channel-logo";
import { KpiName } from "@/components/kpi-name";
import {
  adAccounts,
  budgetLine,
  CAMPAIGN_STATUS,
  campaignAccounts,
  creativeLabel,
  namesByRef,
  overCampaigns,
  spendCheckLine,
  spendKind,
} from "@/lib/ads";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { defaultCurrency, orgCountry } from "@/lib/preferences-server";
import { formatDay } from "@/lib/budgets";
import { platformLabel, platformLogo } from "@/lib/integrations";
import { todayIn } from "@/lib/when";
import { can, rightsIn } from "@/lib/roles";

import { acknowledgeSpendCheck, draftCampaign } from "./actions";
import { DraftFields } from "./draft-fields";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The day after today on the brand's own calendar. */
const tomorrow = (zone: string): string => {
  const d = new Date(`${todayIn(zone)}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
};

/** The brand's paid campaigns (backlog 7.4): drafted, launched and changed by decisions. */
export default async function Ads({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  // A draft started from a post doing better than usual (Analytics, backlog 7.3.2). The account filter is
  // `ad_account`: a plain `account` parameter names a signed-in account and the sign-in proxy takes it off (lib/acting-proxy.ts).
  const { from_post: fromPost, ad_account: accountFilter } = await searchParams;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/ads`);
  const path = { org_id: org, brand_id: brand };
  const [me, campaigns, accounts, alerts, currency, brandRow, zone, country] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns", { params: { path, query: { limit: 100 } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/spend-checks", { params: { path, query: { alerts: "all", limit: 50 } } }).then(data),
    defaultCurrency(client, org),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then((r) => r.data ?? null),
    brandTimeZone(org, brand),
    orgCountry(client, org),
  ]);
  const brandName = brandRow?.name ?? "Your brand";
  const rights = rightsIn(me, org);
  const manager = can(rights, "ads.manage");
  const [connectors, adaptations] = manager
    ? await Promise.all([
        client.GET("/api/v1/orgs/{org_id}/connectors", { params: { path: { org_id: org } } }).then(data),
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", { params: { path, query: { status: "approved", limit: 200 } } })
          .then(data),
      ])
    : [[], []];
  const hero =
    manager && fromPost && UUID.test(fromPost)
      ? await client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}", {
            params: { path: { ...path, publication_id: fromPost } },
          })
          .then((r) => r.data ?? null)
      : null;
  const heroAdaptation = hero && adaptations.some((a) => a.id === hero.adaptation_id) ? hero.adaptation_id : undefined;
  const accountName = (id: string) => {
    const a = accounts.find((x) => x.id === id);
    return a ? `${platformLabel(a.platform)}: ${a.display_name}` : "An ad account";
  };
  const campaignNames = namesByRef(campaigns);
  // The accounts the brand's campaigns run on, to tell them apart and filter by one.
  const onAccounts = campaignAccounts(campaigns, accounts, platformLabel);
  const picked = onAccounts.find((a) => a.id === accountFilter)?.id ?? null;
  const shownCampaigns = picked ? campaigns.filter((c) => c.integration_account_id === picked) : campaigns;
  const byId = new Map(accounts.map((a) => [a.id, a]));
  const usable = adAccounts(accounts, connectors);
  const rulesOf = new Map(connectors.flatMap((c) => (c.ads ? [[c.platform, c.ads] as const] : [])));
  const draftAccounts = usable.flatMap((a) => {
    const rules = rulesOf.get(a.platform);
    return rules ? [{ id: a.id, label: `${platformLabel(a.platform)}: ${a.display_name}`, rules }] : [];
  });
  const first = tomorrow(zone);
  return (
    <>
      <PageHeader
        title="Ads"
        description="Ads on Google and Meta, built from posts you approved. Every change says why, and none can pass your rules or budgets."
      />
      {campaigns.length === 0 ? (
        <Card className="mb-4">
          <EmptyState title="No paid campaigns yet">
            Approve a post in the Studio, connect an ad account under Connected accounts and make a budget; then draft
            the campaign here.
          </EmptyState>
        </Card>
      ) : (
        <>
        {onAccounts.length > 1 ? (
          <nav aria-label="Ad account" className="mos-segmented mos-segmented-wrap mb-3" data-testid="ad-account-filter">
            <Link href={`${base}/ads`} aria-current={picked === null ? "page" : undefined}>
              All accounts
            </Link>
            {onAccounts.map((a) => (
              <Link key={a.id} href={`${base}/ads?ad_account=${a.id}`} aria-current={picked === a.id ? "page" : undefined}>
                {a.label}
              </Link>
            ))}
          </nav>
        ) : null}
        <ul className="mb-4 flex flex-col gap-3" data-testid="ad-campaigns">
          {shownCampaigns.map((c) => {
            const s = CAMPAIGN_STATUS[c.status];
            const on = byId.get(c.integration_account_id);
            return (
              <li key={c.id}>
                <Card className="flex flex-wrap items-center gap-3">
                  {on ? <ChannelTile channel={platformLogo(on.platform)} size={24} /> : null}
                  <Link className="font-medium text-accent hover:underline" href={`${base}/ads/${c.id}`}>
                    {c.name}
                  </Link>
                  <Badge tone={s.tone}>{s.label}</Badge>
                  {c.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  <span className="text-[0.8125rem]" data-testid="ad-campaign-account">
                    {on ? `${platformLabel(on.platform)}: ${on.display_name}` : "An ad account"}
                  </span>
                  <span className="text-[0.8125rem] text-fg-muted">
                    {budgetLine(c)} · {formatDay(c.first_day)} to {formatDay(c.last_day)} · judged by{" "}
                    <KpiName id={c.kpi_key} registryName={c.kpi_key.toUpperCase()} />
                  </span>
                </Card>
              </li>
            );
          })}
        </ul>
        </>
      )}
      <Card role="region" aria-labelledby="spend-checks-title" id="spend-checks" className="mb-4 flex flex-col gap-3">
        <h2 id="spend-checks-title" className="font-medium">
          Spend checks
        </h2>
        <Disclosure label="How spend checks work" openLabel="Hide how spend checks work">
          <p className="text-[0.8125rem] text-fg-muted">
            Each time an ad account&apos;s spending is read, every day is compared with the most its campaigns were allowed
            to spend, as set aside in your budgets at launch. A day over your organization&apos;s limit raises one alert. A
            campaign made on Google or Meta directly, outside this app, is allowed nothing.
          </p>
        </Disclosure>
        {alerts.length === 0 ? (
          <p className="text-sm" data-testid="spend-checks-quiet">
            No day has spent past what was reserved.
          </p>
        ) : (
          <ul className="flex flex-col gap-3" data-testid="spend-alerts">
            {alerts.map((a) => (
              <li key={a.id} className="flex flex-col gap-1 border-b border-border pb-3 last:border-0 last:pb-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">
                    {accountName(a.integration_account_id)}, {formatDay(a.day)}
                  </span>
                  <Badge tone={a.acknowledged_at ? "neutral" : "danger"}>{a.acknowledged_at ? "Acknowledged" : "Overspent"}</Badge>
                  <Badge tone={spendKind(a.kind).tone}>{spendKind(a.kind).label}</Badge>
                  {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                </div>
                <p className="text-sm">{spendCheckLine(a)}</p>
                <ul className="text-[0.8125rem] text-fg-muted">
                  {overCampaigns(a, campaignNames).map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
                {a.acknowledged_at ? (
                  <p className="text-[0.8125rem] text-fg-muted">Acknowledged: {a.acknowledgement}</p>
                ) : manager ? (
                  <ActionForm action={acknowledgeSpendCheck.bind(null, org, brand, a.id)} submitLabel="Acknowledge" variant="secondary">
                    <Field id={`note-${a.id}`} label="What you found or did">
                      <Input id={`note-${a.id}`} name="note" required minLength={3} maxLength={500} />
                    </Field>
                  </ActionForm>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </Card>
      {manager ? (
        <Card role="region" aria-labelledby="new-ad-campaign" className="flex flex-col gap-3">
          <h2 id="new-ad-campaign" className="font-medium">
            Draft a campaign
          </h2>
          {heroAdaptation ? (
            <p className="text-sm" data-testid="from-hero-post">
              Starting from a post doing better than usual: its creative is chosen below.
            </p>
          ) : null}
          {adaptations.length === 0 || draftAccounts.length === 0 ? (
            <EmptyState title={adaptations.length === 0 ? "No approved ad content yet" : "No ad account connected"}>
              {adaptations.length === 0
                ? "Adapt an approved post for a channel in the Studio and approve it."
                : "Connect your Meta Ads or Google Ads account under Connected accounts."}
            </EmptyState>
          ) : (
            <ActionForm action={draftCampaign.bind(null, org, brand)} submitLabel="Draft campaign">
              <DraftFields
                accounts={draftAccounts}
                creatives={adaptations.map((a) => ({
                  id: a.id,
                  label: creativeLabel(a),
                  text: typeof a.copy.text === "string" ? a.copy.text : "",
                  images: a.asset_version_ids.map((id) => `${base}/assets/versions/${id}/file`),
                }))}
                creative={heroAdaptation}
                brandName={brandName}
                currency={currency}
                country={country}
                firstDay={first}
                fromHero={Boolean(heroAdaptation)}
                hasWhatsApp={accounts.some((a) => a.channel === "whatsapp" && a.status === "connected")}
              />
            </ActionForm>
          )}
        </Card>
      ) : null}
    </>
  );
}
