import {
  CurrencyPicker,
  Badge,
  Card,
  EmptyState,
  Field,
  Input,
  PageHeader,
  Select,
  Textarea,
} from "@mos/ui";
import Link from "next/link";

import { BudgetPace } from "@/components/budget-pace";
import { ActionForm } from "@/components/action-form";
import { MoreFields } from "@/components/more-fields";
import { api, data, ownRoles } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { defaultCurrency } from "@/lib/preferences-server";
import {
  channelOptions,
  demoCountedMinor,
  demoLine,
  leftLine,
  otherBrands,
  periodLabel,
  PERIODS,
  scopeLabel,
  usedLine,
  usedPercent,
  timeZoneOptions,
  windowLabel,
} from "@/lib/budgets";
import { isOpen } from "@/lib/campaigns";
import { zoneName } from "@/lib/when";
import { can, canOrgWide, rightsIn, roleIn, whoCan } from "@/lib/roles";

import { createBudget } from "./actions";
import { UsedMeter } from "./used-meter";

export default async function Budgets({
  params,
}: {
  params: Promise<{ org: string; brand: string }>;
}) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/budgets`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [me, budgets, retired, brands, campaigns, currency, zone] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/budgets", {
        params: { path: { org_id: org }, query: { brand_id: brand } },
      })
      .then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/budgets", {
        params: {
          path: { org_id: org },
          query: { brand_id: brand, status: "retired" },
        },
      })
      .then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands", orgPath)
      .then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", {
        params: { path: { org_id: org, brand_id: brand } },
      })
      .then((r) => data(r, base)),
    defaultCurrency(client, org),
    brandTimeZone(org, brand),
  ]);
  const accountsOf = (brandId: string) =>
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", {
        params: { path: { org_id: org, brand_id: brandId } },
      })
      .then((r) => r.data ?? []);
  // How much of each budget's count comes from simulated ad accounts, to badge it. An
  // org-wide budget counts other brands' campaigns too, so their accounts are read as well.
  const spendLines = new Map(
    await Promise.all(
      budgets.map(async (b) => {
        const lines = b.current
          ? ((
              await client.GET("/api/v1/orgs/{org_id}/budgets/{budget_id}/spend", {
                params: { path: { org_id: org, budget_id: b.id }, query: { window_start: b.current.start } },
              })
            ).data ?? [])
          : [];
        return [b.id, lines] as const;
      }),
    ),
  );
  const [accounts, others] = await Promise.all([
    accountsOf(brand),
    Promise.all(otherBrands([...spendLines.values()].flat(), brand).map(accountsOf)),
  ]);
  const allAccounts = [...accounts, ...others.flat()];
  const demoSpend = new Map(
    [...spendLines].map(([id, lines]) => [id, demoCountedMinor(lines, allAccounts)] as const),
  );
  const rights = rightsIn(me, org);
  const canCreate = can(rights, "budget.manage");
  // A budget for the whole organization: only someone with every brand (all_brands_required).
  const canCoverOrg = canOrgWide(me, org, "budget.manage");
  // Who may lower a budget (governance.manage), the business's own roles included, and
  // never "your Super Admin" to the Super Admin.
  const lowerers = whoCan("governance.manage", { roles: await ownRoles(client, org), reader: roleIn(me, org) });
  const lowerersInText = lowerers.charAt(0).toLowerCase() + lowerers.slice(1);
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const campaignName = (id: string) => campaigns.find((c) => c.id === id)?.name;
  const here = brandName(brand) ?? "this brand";

  return (
    <>
      <PageHeader
        title="Budgets"
        description={`Your spending limits. Money is set aside before anything runs, and nothing new starts once a hard limit is reached. What an ad platform reports it spent always counts, so a budget can show over its limit; its campaigns are then paused. ${canCreate ? "Only you create, raise or retire a budget" : "Only your Super Admin creates, raises or retires a budget"}; ${lowerersInText} can lower one.`}
      />
      <div className="flex max-w-4xl flex-col gap-4">
        <Card
          role="region"
          aria-label="Active budgets"
          className="flex flex-col gap-3"
        >
          <h2 className="font-medium">Budgets that cover {here}</h2>
          {budgets.length === 0 ? (
            <EmptyState title="No budgets yet">
              Nothing can be spent until a budget covers it, in the same currency: no ads, no paid messages.
            </EmptyState>
          ) : (
            <ul className="flex flex-col gap-3">
              {budgets.map((b) => (
                <li
                  key={b.id}
                  aria-label={b.name}
                  className="flex flex-col gap-2 border-b border-border pb-3 last:border-0"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      className="font-medium underline"
                      href={`${base}/${b.id}`}
                    >
                      {b.name}
                    </Link>
                    <Badge tone={b.hard ? "danger" : "warning"}>
                      {b.hard ? "Hard" : "Soft"}
                    </Badge>
                    {b.protected ? <Badge tone="info">Protected</Badge> : null}
                  </div>
                  <p className="text-[0.8125rem] text-fg-muted">
                    {scopeLabel(b, brandName, campaignName)}. {periodLabel(b)},{" "}
                    {zoneName(b.time_zone)}.
                  </p>
                  {b.current ? (
                    <div className="flex flex-col gap-1 text-sm">
                      <span className="text-[0.8125rem] text-fg-muted">
                        {windowLabel(b.current)}
                      </span>
                      <UsedMeter
                        label={`${b.name} used`}
                        percent={usedPercent(b.current)}
                      />
                      <span>
                        {usedLine(b.current, b.currency)}.{" "}
                        {leftLine(b.current, b.currency)}.
                      </span>
                      {(demoSpend.get(b.id) ?? 0) > 0 ? (
                        <span className="flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-muted">
                          <Badge tone="warning">Demo data</Badge>
                          {demoLine(demoSpend.get(b.id) ?? 0, b.currency)}
                        </span>
                      ) : null}
<BudgetPace budget={b} />
                    </div>
                  ) : (
                    <p className="text-[0.8125rem] text-fg-muted">
                      Its last day has passed.
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
        {canCreate ? (
          <Card
            role="region"
            aria-label="Make a budget"
            className="flex flex-col gap-3"
          >
            <h2 className="font-medium">Make a budget</h2>
            <p className="text-[0.8125rem] text-fg-muted">
              Anything that costs money counts against every budget that covers
              it: the business&apos;s, the brand&apos;s, a channel&apos;s
              and a campaign&apos;s. You confirm it&apos;s you before it is
              saved.
            </p>
            <ActionForm
              action={createBudget.bind(null, org, brand)}
              submitLabel="Make budget"
              className="grid gap-3 sm:grid-cols-2"
            >
              <Field id="name" label="Name">
                <Input id="name" name="name" maxLength={120} required />
              </Field>
              <Field id="where" label="Covers">
                <Select id="where" name="where" defaultValue="brand">
                  <option value="brand">This brand ({here})</option>
                  {canCoverOrg ? <option value="org">The whole business</option> : null}
                </Select>
              </Field>
              <Field id="period" label="Limit applies">
                <Select id="period" name="period" defaultValue="month">
                  {PERIODS.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="starts_on" label="First day">
                <Input id="starts_on" name="starts_on" type="date" required />
              </Field>
              <Field
                id="ends_on"
                label="Last day (optional)"
                hint="Needed for a budget in total."
              >
                <Input id="ends_on" name="ends_on" type="date" />
              </Field>
              <Field
                id="limit"
                label="Limit"
                hint="For each period, or in total."
              >
                <Input id="limit" name="limit" inputMode="decimal" required />
              </Field>
              <Field id="hard" label="When it is reached">
                <Select id="hard" name="hard" defaultValue="hard">
                  <option value="hard">Hard: nothing passes it</option>
                  <option value="soft">
                    Soft: going over needs someone to approve
                  </option>
                </Select>
              </Field>
              <MoreFields className="sm:col-span-2" label="Channel, campaign, currency and more">
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field
                    id="channel"
                    label="Channel (optional)"
                    hint="Only one ad platform's spending, or only WhatsApp message charges. Leave it on all for every channel."
                  >
                    <Select id="channel" name="channel" defaultValue="">
                      <option value="">All channels</option>
                      {channelOptions(accounts.map((a) => a.channel)).map((c) => (
                        <option key={c.value} value={c.value}>
                          {c.label}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field
                    id="campaign_id"
                    label="Campaign (optional)"
                    hint="Only one campaign's spending, in this brand."
                  >
                    <Select id="campaign_id" name="campaign_id" defaultValue="">
                      <option value="">Any campaign</option>
                      {campaigns.filter(isOpen).map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field
                    id="time_zone"
                    label="Time zone"
                    hint="Days, weeks and months start at midnight here."
                  >
                    <Select id="time_zone" name="time_zone" defaultValue={zone} required>
                      {timeZoneOptions(zone).map((z) => (
                        <option key={z.value} value={z.value}>
                          {z.label}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field id="currency" label="Currency">
                    <CurrencyPicker id="currency" name="currency" defaultValue={currency} />
                  </Field>
                  <label className="flex items-start gap-2 text-sm">
                    <input type="checkbox" name="protected" className="mt-1" />
                    <span>
                      Protected: its money is not moved to other budgets
                    </span>
                  </label>
                  <div className="sm:col-span-2">
                    <Field id="note" label="Note (optional)">
                      <Textarea
                        id="note"
                        name="note"
                        maxLength={500}
                        rows={2}
                      />
                    </Field>
                  </div>
                </div>
              </MoreFields>
            </ActionForm>
          </Card>
        ) : (
          <p className="text-[0.8125rem] text-fg-muted">Only your Super Admin makes budgets.</p>
        )}
        {retired.length > 0 ? (
          <Card
            role="region"
            aria-label="Retired budgets"
            className="flex flex-col gap-2"
          >
            <h2 className="font-medium">Retired budgets</h2>
            <ul className="flex flex-col gap-1 text-sm">
              {retired.map((b) => (
                <li key={b.id}>
                  <Link className="text-accent hover:underline" href={`${base}/${b.id}`}>
                    {b.name}
                  </Link>{" "}
                  <span className="text-fg-muted">
                    ({scopeLabel(b, brandName, campaignName)})
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
      </div>
    </>
  );
}
