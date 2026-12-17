import { Badge, Card, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { adAccounts, budgetLine, CAMPAIGN_STATUS, creativeLabel, MANAGER_ROLES, overCampaigns, spendCheckLine } from "@/lib/ads";
import { api, data } from "@/lib/api";
import { formatDay } from "@/lib/budgets";
import { platformLabel } from "@/lib/integrations";

import { acknowledgeSpendCheck, draftCampaign } from "./actions";
import { DecisionFields } from "./decision-fields";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const tomorrow = (): string => {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const d = new Date(`${today}T00:00:00Z`);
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
  // A draft started from a post doing better than usual (Analytics, backlog 7.3.2).
  const { from_post: fromPost } = await searchParams;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/ads`);
  const path = { org_id: org, brand_id: brand };
  const [me, campaigns, accounts, alerts] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns", { params: { path, query: { limit: 100 } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/spend-checks", { params: { path, query: { alerts: "all", limit: 50 } } }).then(data),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const manager = MANAGER_ROLES.includes(role);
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
  const usable = adAccounts(accounts, connectors);
  const first = tomorrow();
  return (
    <>
      <PageHeader
        title="Ads"
        description="Paid campaigns from approved creative on the brand's ad accounts. A launch, a pause, a resume and a new budget are each a decision: why, on what data and what it expects of a KPI by when. The Action Gateway decides each one and holds the most a campaign can cost in every budget around it; what happened is judged from the numbers once the days have passed."
      />
      {campaigns.length === 0 ? (
        <Card className="mb-4">
          <EmptyState title="No paid campaigns yet">
            Approve creative in the Studio, connect an ad account under Integrations and make a budget, then draft the
            campaign here.
          </EmptyState>
        </Card>
      ) : (
        <ul className="mb-4 flex flex-col gap-3" data-testid="ad-campaigns">
          {campaigns.map((c) => {
            const s = CAMPAIGN_STATUS[c.status];
            return (
              <li key={c.id}>
                <Card className="flex flex-wrap items-center gap-3">
                  <Link className="font-medium text-accent hover:underline" href={`${base}/ads/${c.id}`}>
                    {c.name}
                  </Link>
                  <Badge tone={s.tone}>{s.label}</Badge>
                  {c.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
                  <span className="text-[13px] text-fg-muted">
                    {budgetLine(c)} · {formatDay(c.first_day)} to {formatDay(c.last_day)} · {c.kpi_key.toUpperCase()}
                  </span>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
      <Card role="region" aria-labelledby="spend-checks-title" id="spend-checks" className="mb-4 flex flex-col gap-3">
        <h2 id="spend-checks-title" className="font-medium">
          Spend checks
        </h2>
        <p className="text-[13px] text-fg-muted">
          After every read of an ad account&apos;s spend, each day is checked against the most the reservations allowed its
          campaigns. A day past the organization&apos;s threshold alerts once; a campaign made on the platform itself is
          allowed nothing.
        </p>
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
                  <Badge tone={a.kind === "confirmed" ? "success" : "neutral"}>{a.kind}</Badge>
                  {a.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
                </div>
                <p className="text-sm">{spendCheckLine(a)}</p>
                <ul className="text-[13px] text-fg-muted">
                  {overCampaigns(a).map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
                {a.acknowledged_at ? (
                  <p className="text-[13px] text-fg-muted">Acknowledged: {a.acknowledgement}</p>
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
          {adaptations.length === 0 || usable.length === 0 ? (
            <EmptyState title={adaptations.length === 0 ? "No approved creative yet" : "No ad account connected"}>
              {adaptations.length === 0
                ? "Adapt approved content for a channel in the Studio and approve it."
                : "Connect the brand's Meta Ads or Google Ads account under Integrations."}
            </EmptyState>
          ) : (
            <ActionForm action={draftCampaign.bind(null, org, brand)} submitLabel="Draft campaign">
              <Field id="name" label="Name">
                <Input id="name" name="name" required maxLength={100} placeholder="Monsoon hill stations" />
              </Field>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id="integration_account_id" label="Ad account">
                  <Select id="integration_account_id" name="integration_account_id" defaultValue={usable[0]?.id}>
                    {usable.map((a) => (
                      <option key={a.id} value={a.id}>
                        {platformLabel(a.platform)}: {a.display_name}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="adaptation_id" label="Creative">
                  <Select id="adaptation_id" name="adaptation_id" defaultValue={heroAdaptation ?? adaptations[0]?.id}>
                    {adaptations.map((a) => (
                      <option key={a.id} value={a.id}>
                        {creativeLabel(a)}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="objective" label="Objective (optional)" hint="The platform's own, such as OUTCOME_TRAFFIC or SEARCH; its first by default.">
                  <Input id="objective" name="objective" maxLength={60} />
                </Field>
                <Field id="kpi_key" label="KPI that judges it" hint="A key of the KPI registry, such as cpc or ctr.">
                  <Input id="kpi_key" name="kpi_key" required maxLength={80} defaultValue="cpc" />
                </Field>
              </div>
              <Field id="hypothesis" label="Hypothesis">
                <Textarea
                  id="hypothesis"
                  name="hypothesis"
                  required
                  maxLength={2000}
                  rows={2}
                  defaultValue={
                    heroAdaptation
                      ? "This post is doing much better than the brand's usual posts; paid reach for it should do better than for other creative."
                      : undefined
                  }
                />
              </Field>
              <div className="grid gap-3 sm:grid-cols-4">
                <Field id="locations" label="Countries" hint="Two-letter codes, comma separated.">
                  <Input id="locations" name="locations" required maxLength={200} defaultValue="IN" />
                </Field>
                <Field id="languages" label="Languages (optional)" hint="Two-letter codes.">
                  <Input id="languages" name="languages" maxLength={100} defaultValue="en" />
                </Field>
                <Field id="age_min" label="Youngest">
                  <Input id="age_min" name="age_min" type="number" min={13} max={65} defaultValue="18" />
                </Field>
                <Field id="age_max" label="Oldest" hint="65 means 65 and over.">
                  <Input id="age_max" name="age_max" type="number" min={13} max={65} defaultValue="65" />
                </Field>
              </div>
              <div className="grid gap-3 sm:grid-cols-5">
                <Field id="budget_kind" label="Budget">
                  <Select id="budget_kind" name="budget_kind" defaultValue="daily">
                    <option value="daily">Each day</option>
                    <option value="lifetime">In total</option>
                  </Select>
                </Field>
                <Field id="budget" label="Amount">
                  <Input id="budget" name="budget" required inputMode="decimal" maxLength={20} placeholder="2000" />
                </Field>
                <Field id="currency" label="Currency" hint="The ad account's.">
                  <Input id="currency" name="currency" required pattern="[A-Za-z]{3}" maxLength={3} defaultValue="INR" />
                </Field>
                <Field id="first_day" label="First day">
                  <Input id="first_day" name="first_day" type="date" required defaultValue={first} />
                </Field>
                <Field id="last_day" label="Last day">
                  <Input id="last_day" name="last_day" type="date" required />
                </Field>
              </div>
              <DecisionFields prefix="launch_" kpi="cpc" refs="kpi:cpc" />
            </ActionForm>
          )}
        </Card>
      ) : null}
    </>
  );
}
