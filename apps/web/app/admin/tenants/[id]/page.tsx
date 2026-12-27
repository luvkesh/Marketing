import { Badge, Button, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import type { ReactNode } from "react";

import { BackLink } from "@/components/back-link";
import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import { ADMIN_SIGN_IN, adminApi } from "@/lib/admin";
import { type ArtName, pageArtStyle } from "@/lib/art";
import { LIMIT_LABEL, usageText, usedShare } from "@/lib/plan";
import { catalogueKeyFor } from "@/lib/plan-choices";
import {
  DECLINED_TEXT,
  TENANT_STATUS,
  TENANT_VIEWS,
  type Metric,
  USAGE_ART,
  USAGE_LABEL,
  actorArt,
  actorText,
  agoText,
  auditPrefix,
  detailText,
  isTenantId,
  monthLabel,
  monthOf,
  nextChange,
  parseView,
  recentMonths,
  regionName,
  roleText,
  spendText,
  tenantName,
  usageRows,
  usageValue,
} from "@/lib/tenants";

import { changeTenant, declinePlanRequest, setPlan } from "../../actions";
import { AdminRefused } from "../../refused";

export const dynamic = "force-dynamic";

const LIMIT_ART: Record<TenantDetail["plan"]["limits"][number]["limit"], ArtName> = {
  seats: "users",
  brands: "palette",
  ai_spend_month_minor: "coins",
  posts_month: "megaphone",
};

type Search = { view?: string; month?: string; before?: string; action?: string; declined?: string };
type Client = Awaited<ReturnType<typeof adminApi>>;

function getDetail(client: Client, id: string) {
  return client.GET("/admin/v1/tenants/{org_id}", { params: { path: { org_id: id } } });
}
type TenantDetail = NonNullable<Awaited<ReturnType<typeof getDetail>>["data"]>;

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "UTC",
    timeZoneName: "short",
  });
const day = (iso: string) =>
  new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

export default async function TenantPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Search>;
}) {
  const { id } = await params;
  const search = await searchParams;
  const view = parseView(search.view);
  // A malformed or unknown business ID in the link is a plain "not found" page.
  if (!isTenantId(id)) notFound();
  const client = await adminApi();
  const { data: detail, error, response } = await getDetail(client, id);
  if (response.status === 401) redirect(ADMIN_SIGN_IN);
  if (response.status === 404) notFound();
  if (detail === undefined) return <AdminRefused error={error} />;
  const t = detail.tenant;
  const change = nextChange(t.status);
  return (
    <main
      className="mx-auto max-w-6xl px-4 py-8"
      data-page-art=""
      style={pageArtStyle(t.status === "suspended" ? "circle-pause" : "shopping-bag")}
    >
      <p className="mb-3 text-sm">
        <BackLink href="/admin" className="text-accent hover:underline">
          All businesses
        </BackLink>
      </p>
      <PageHeader
        title={tenantName(t.name)}
        description={`Customer since ${day(t.created_at)} · last active ${agoText(t.last_activity_at).toLowerCase()} · ${detail.plan.name} plan`}
        actions={
          <div className="flex flex-wrap gap-2">
            <Badge tone={TENANT_STATUS[t.status].tone}>{TENANT_STATUS[t.status].label}</Badge>
            {t.data_realm === "demo" ? <Badge tone="info">Demo data</Badge> : null}
          </div>
        }
      />
      <nav aria-label="Business views" className="mos-segmented mb-6">
        {TENANT_VIEWS.map((v) =>
          v.key === view ? (
            <span key={v.key} aria-current="page" className="inline-flex items-center gap-1.5">
              <Art name={v.art} size={20} small eager />
              {v.label}
            </span>
          ) : (
            <Link
              key={v.key}
              href={v.key === "overview" ? `/admin/tenants/${id}` : `/admin/tenants/${id}?view=${v.key}`}
              className="inline-flex items-center gap-1.5"
            >
              <Art name={v.art} size={20} small eager />
              {v.label}
            </Link>
          ),
        )}
      </nav>
      {search.declined === "1" && !t.plan_request ? (
        // The decline form is gone with the request, so its answer is shown here.
        <div className="mb-6">
          <InlineAlert tone="success" title={DECLINED_TEXT} />
        </div>
      ) : null}
      {view === "overview" ? <Overview detail={detail} client={client} change={change} /> : null}
      {view === "people" ? <People detail={detail} /> : null}
      {view === "usage" ? <Usage id={id} month={search.month} since={t.created_at} client={client} /> : null}
      {view === "audit" ? <Audit id={id} before={search.before} action={search.action} client={client} /> : null}
    </main>
  );
}

function Section({
  title,
  art,
  children,
  hint,
}: {
  title: string;
  art: ArtName;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        {/* The picture stands on the card itself: no tile behind it (no box inside a box). */}
        <Art name={art} size={44} />
        <div>
          <h2 className="text-lg font-semibold">{title}</h2>
          {hint ? <p className="text-[0.8125rem] text-fg-muted">{hint}</p> : null}
        </div>
      </div>
      {children}
    </Card>
  );
}

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(8rem,auto)_1fr] gap-x-4 gap-y-2 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-fg-muted">{label}</dt>
          <dd className="min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

async function Overview({
  detail,
  client,
  change,
}: {
  detail: TenantDetail;
  client: Client;
  change: "suspend" | "resume" | null;
}) {
  const t = detail.tenant;
  const { data: plans } = await client.GET("/admin/v1/plans");
  const { data: listed } = await client.GET("/admin/v1/price-list");
  // The catalogue's plans, then the price list's plans a business can ask for that are not in
  // it yet (setting one adds it, as plans-sync would).
  const choices = [
    ...(plans ?? []).map((p) => ({ key: p.key, name: p.name })),
    ...(listed ?? [])
      .filter((l) => !(plans ?? []).some((p) => p.key === l.catalogue_key))
      .map((l) => ({ key: l.catalogue_key, name: `${l.name} (from the price list)` })),
  ];
  const askedKey = t.plan_request ? catalogueKeyFor(t.plan_request, choices) : null;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Section title="Details" art="clipboard-list">
        <Facts
          rows={[
            ["Business ID", <span key="id" className="font-mono text-[0.8125rem]">{t.id}</span>],
            ["Legal name", detail.legal_name ?? "Not given"],
            ["Currency", detail.default_currency],
            ["Data region", regionName(detail.region)],
            ["Brands", detail.brands.length.toLocaleString("en-IN")],
            ["Members", t.members.toLocaleString("en-IN")],
            ["AI cost this month", spendText(t.ai_cost_month ?? [])],
            ["Deletion", t.purge_after ? `Scheduled: purged ${day(t.purge_after)}` : "None asked for"],
          ]}
        />
      </Section>
      <Section
        title={change === "resume" ? "Resume this business" : "Suspend this business"}
        art={change === "resume" ? "rocket" : "circle-pause"}
        hint={
          change === "resume"
            ? "Its members get access again. Pauses they set stay as they were."
            : "Its members are shut out and nothing goes out for it (posts, replies, emails, ads) until you resume it."
        }
      >
        {change ? (
          <ActionForm
            // The reason is cleared once it is saved: it never carries over to the next
            // suspend or resume, one click away.
            resetOnSuccess
            action={changeTenant.bind(null, t.id, change)}
            submitLabel={change === "suspend" ? "Suspend" : "Resume"}
            pendingLabel={change === "suspend" ? "Suspending…" : "Resuming…"}
            variant={change === "suspend" ? "danger" : "secondary"}
            className="flex flex-col gap-3"
          >
            <Field id="status-reason" label={`Reason to ${change} ${tenantName(t.name)}`} hint="Kept in its audit log.">
              <Input id="status-reason" name="reason" minLength={3} maxLength={500} required />
            </Field>
          </ActionForm>
        ) : (
          <p className="text-sm text-fg-muted">Deleted businesses cannot change.</p>
        )}
      </Section>
      <Section title={`Plan: ${detail.plan.name}`} art="chart-column" hint="What the plan allows and what is used now (UTC month).">
        <ul className="flex flex-col gap-3">
          {detail.plan.limits.map((l) => {
            const share = usedShare(l);
            return (
              <li key={l.limit} className="flex flex-col gap-1 text-sm">
                <div className="flex justify-between gap-3">
                  <span className="inline-flex items-center gap-2">
                    <Art name={LIMIT_ART[l.limit]} size={24} small />
                    {LIMIT_LABEL[l.limit]}
                  </span>
                  <span className={l.reached ? "font-medium text-warning" : "text-fg-muted"}>
                    {usageText(l, detail.plan.ai_currency)}
                  </span>
                </div>
                {share !== null ? (
                  <div
                    className="h-1.5 overflow-hidden rounded-full bg-surface-muted"
                    role="meter"
                    aria-label={`${LIMIT_LABEL[l.limit]} used`}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={share}
                  >
                    <div className={`h-full rounded-full ${l.reached ? "bg-warning" : "bg-accent"}`} style={{ width: `${share}%` }} />
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
        {t.plan_request ? (
          <InlineAlert
            tone="info"
            title={`Asked for ${t.plan_request.name}${t.plan_request.has_fee === false ? "" : ` (${t.plan_request.billing})`} on ${day(t.plan_request.created_at)}`}
          >
            {t.plan_request.note ? <p>&ldquo;{t.plan_request.note}&rdquo;</p> : null}
            <p>
              Set up the bill with them, then change the plan below. Changing the plan closes the request; so does
              declining it.
            </p>
            {askedKey === null ? <p>{t.plan_request.name} is not a plan that can be set. Decline the request instead.</p> : null}
          </InlineAlert>
        ) : null}
        {change ? (
          <ActionForm
            resetOnSuccess
            action={setPlan.bind(null, t.id)}
            submitLabel="Change plan"
            pendingLabel="Changing…"
            variant="secondary"
            className="mt-2 flex flex-col gap-3 border-t border-border pt-4"
          >
            <Field id="plan-key" label="New plan">
              <Select
                id="plan-key"
                name="plan_key"
                defaultValue={askedKey ?? detail.plan.key}
              >
                {choices.map((p) => (
                  <option key={p.key} value={p.key}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field id="plan-reason" label="Reason for the change" hint="Kept in its audit log.">
              <Input
                id="plan-reason"
                name="reason"
                minLength={3}
                maxLength={500}
                required
                defaultValue={t.plan_request ? "Asked for it on Plan & usage" : undefined}
              />
            </Field>
          </ActionForm>
        ) : null}
        {change && t.plan_request ? (
          // Closes the request without changing the plan (they stay, or it cannot be offered).
          <ActionForm
            action={declinePlanRequest.bind(null, t.id)}
            submitLabel="Decline the request"
            pendingLabel="Declining…"
            variant="danger-quiet"
            className="mt-2 flex flex-col gap-3 border-t border-border pt-4"
          >
            <Field
              id="decline-reason"
              label="Why it is declined"
              hint="Kept in its audit log. The business sees on Plan & usage that it was declined, with this reason."
            >
              <Input id="decline-reason" name="reason" minLength={3} maxLength={500} required />
            </Field>
          </ActionForm>
        ) : null}
      </Section>
      <Section title="Plan history" art="history" hint="Newest first.">
        {detail.plan_history.length === 0 ? (
          <p className="text-sm text-fg-muted">Never changed: on the default plan since it joined.</p>
        ) : (
          <ul className="flex flex-col divide-y divide-border text-sm">
            {detail.plan_history.map((h) => (
              <li key={`${h.plan_key}-${h.set_at}`} className="py-2">
                <p className="font-medium">
                  {(plans ?? []).find((p) => p.key === h.plan_key)?.name ?? h.plan_key}
                  <span className="font-normal text-fg-muted"> · {day(h.set_at)}</span>
                </p>
                <p className="text-fg-muted">
                  {h.reason} ({h.set_by})
                </p>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Brands" art="palette">
        {detail.brands.length === 0 ? (
          <p className="text-sm text-fg-muted">No brands yet.</p>
        ) : (
          <ul className="flex flex-col divide-y divide-border text-sm">
            {detail.brands.map((b) => (
              <li key={b.id} className="flex items-center justify-between gap-3 py-2">
                <span className="inline-flex items-center gap-2 font-medium">
                  <Art name="sparkles" size={22} small />
                  {b.name}
                </span>
                <span className="flex items-center gap-2 text-fg-muted">
                  {b.status === "active" ? null : <Badge>{b.status}</Badge>}
                  Since {day(b.created_at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

function People({ detail }: { detail: TenantDetail }) {
  return (
    <div className="flex flex-col gap-4">
      <Card className="overflow-x-auto p-0" role="region" aria-label="Members" tabIndex={0}>
        {detail.people.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No members." />
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left">
              <tr>
                <th className="px-4 py-2">Person</th>
                <th className="px-4 py-2">Role</th>
                <th className="px-4 py-2">Brands</th>
                <th className="px-4 py-2">Status</th>
                <th className="px-4 py-2">Joined</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {detail.people.map((p) => (
                <tr key={p.user_id} aria-label={p.email}>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-3">
                      <Art name={p.role === "owner" ? "key" : "contact"} size={28} small />
                      <div>
                        <p className="font-medium">{p.name ?? p.email}</p>
                        {p.name ? <p className="text-[0.8125rem] text-fg-muted">{p.email}</p> : null}
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3">{roleText(p.role, p.custom_role)}</td>
                  <td className="px-4 py-3 text-fg-muted">
                    {p.all_brands ? "All brands" : `${p.brand_count ?? 0} of ${detail.brands.length}`}
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={p.status === "active" ? "success" : "neutral"}>
                      {p.status === "active" ? "Active" : p.status === "invited" ? "Invited" : "Removed"}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-fg-muted">{day(p.since)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <Section title="Open invitations" art="mail" hint="Invited, not yet joined, and not expired.">
        {detail.invitations.length === 0 ? (
          <p className="text-sm text-fg-muted">None.</p>
        ) : (
          <ul className="flex flex-col divide-y divide-border text-sm">
            {detail.invitations.map((i) => (
              <li key={`${i.email}-${i.created_at}`} className="flex flex-wrap justify-between gap-2 py-2">
                <span className="font-medium">{i.email}</span>
                <span className="text-fg-muted">
                  {roleText(i.role, null)} · expires {day(i.expires_at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

async function Usage({
  id,
  month,
  since,
  client,
}: {
  id: string;
  month: string | undefined;
  since: string;
  client: Client;
}) {
  const months = recentMonths(new Date(), 6, since);
  const chosen = month && /^\d{4}-(0[1-9]|1[0-2])$/.test(month) ? month : (months[0] ?? monthOf(since));
  // Before it joined there is nothing to count: say so rather than show noughts.
  const joined = monthOf(since);
  const before = chosen < joined;
  const { data, error } = before
    ? { data: undefined, error: undefined }
    : await client.GET("/admin/v1/tenants/{org_id}/usage", {
        params: { path: { org_id: id }, query: { month: chosen } },
      });
  return (
    <div className="flex flex-col gap-4">
      <nav aria-label="Month" className="mos-segmented">
        {months.map((m) =>
          m === chosen ? (
            <span key={m} aria-current="page">
              {monthLabel(m)}
            </span>
          ) : (
            <Link key={m} href={`/admin/tenants/${id}?view=usage&month=${m}`}>
              {monthLabel(m)}
            </Link>
          ),
        )}
      </nav>
      {before ? (
        <InlineAlert
          tone="info"
          title={`Not a customer yet in ${monthLabel(chosen)}. It joined in ${monthLabel(joined)}.`}
        />
      ) : data === undefined ? (
        <AdminRefused error={error} inline />
      ) : (
        <Section
          title={`Usage in ${monthLabel(data.month)}`}
          art="receipt"
          hint={
            data.open
              ? "This month is still open: the numbers grow until it ends (UTC)."
              : data.statement
                ? `Closed by its owners on ${day(data.statement.closed_at)}${data.matches_statement === false ? ", and the records no longer match the closed statement" : ""}.`
                : "This month has ended. Its owners have not closed it yet."
          }
        >
          <UsageTable figures={usageRows(data.figures)} />
          <p className="text-[0.8125rem] text-fg-muted">
            Counted from the records themselves. Costs are what the AI providers charge, before any
            price to the business. Demo and test data are left out.
          </p>
        </Section>
      )}
    </div>
  );
}

function UsageTable({ figures }: { figures: Metric[] }) {
  return (
    <table className="w-full text-sm">
      <thead className="border-b border-border text-left">
        <tr>
          <th className="py-2 pr-4">What</th>
          <th className="py-2 text-right">Amount</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border">
        {figures.map((f) => (
          <tr key={`${f.kpi}-${f.currency ?? ""}-${f.data_realm ?? ""}`}>
            <td className="py-2 pr-4">
              <span className="inline-flex items-center gap-2.5">
                {f.kpi === "usage.whatsapp_messages_sent" ? (
                  <ChannelLogo channel="whatsapp" size={26} />
                ) : (
                  <Art name={USAGE_ART[f.kpi] ?? "chart-column"} size={26} small />
                )}
                <span>
                  {USAGE_LABEL[f.kpi] ?? f.kpi}
                  {f.unit === "minor" && f.currency ? <span className="text-fg-muted"> ({f.currency})</span> : null}
                </span>
              </span>
            </td>
            <td className="py-2 text-right tabular-nums">{usageValue(f)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

async function Audit({
  id,
  before,
  action,
  client,
}: {
  id: string;
  before: string | undefined;
  action: string | undefined;
  client: Client;
}) {
  const beforeSeq = before && /^\d+$/.test(before) ? Number(before) : undefined;
  const { prefix, invalid } = auditPrefix(action);
  const { data, error } = await client.GET("/admin/v1/tenants/{org_id}/audit", {
    params: { path: { org_id: id }, query: { before_seq: beforeSeq, action: prefix, limit: 50 } },
  });
  if (data === undefined) return <AdminRefused error={error} inline />;
  const base = `/admin/tenants/${id}?view=audit${prefix ? `&action=${prefix}` : ""}`;
  return (
    <div className="flex flex-col gap-4">
      <form method="get" className="flex flex-col gap-1.5" role="search" aria-label="Filter the audit trail">
        <input type="hidden" name="view" value="audit" />
        {/* The hint sits under the whole row, so the buttons line up with the box, not with the hint. */}
        <div className="flex flex-wrap items-end gap-3">
          <Field id="action" label="Action starts with">
            <Input
              id="action"
              name="action"
              defaultValue={prefix ?? ""}
              pattern="[A-Za-z0-9_.]+"
              aria-describedby="action-hint"
            />
          </Field>
          <Button type="submit" variant="secondary">
            Filter
          </Button>
          {prefix || invalid ? (
            <Button asChild variant="secondary">
              <Link href={`/admin/tenants/${id}?view=audit`}>Clear</Link>
            </Button>
          ) : null}
        </div>
        <p id="action-hint" className="text-[0.8125rem] text-fg-muted">
          For example org., publication. or membership.
        </p>
      </form>
      {invalid ? (
        <InlineAlert
          tone="warning"
          title="That filter could not be used: use letters, digits, dots and underscores, such as org. Showing every event."
        />
      ) : null}
      <Card className="overflow-x-auto p-0" role="region" aria-label="Audit trail" tabIndex={0}>
        {data.events.length === 0 ? (
          <div className="p-4">
            <EmptyState title={prefix ? "No events match." : "Nothing recorded yet."} />
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left">
              <tr>
                <th className="px-4 py-2">When</th>
                <th className="px-4 py-2">Who</th>
                <th className="px-4 py-2">What</th>
                <th className="px-4 py-2">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.events.map((e) => (
                <tr key={e.seq} className="align-top">
                  <td className="whitespace-nowrap px-4 py-3 text-fg-muted">{when(e.occurred_at)}</td>
                  <td className="px-4 py-3">
                    <span className="inline-flex items-center gap-2">
                      <Art name={actorArt(e.actor_type)} size={24} small />
                      {actorText(e)}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <span className="font-mono text-[0.8125rem]">{e.action}</span>
                    <p className="text-[0.75rem] text-fg-muted">{e.entity_type}</p>
                  </td>
                  <td className="max-w-md px-4 py-3 break-words text-fg-muted">{detailText(e.data)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <div className="flex gap-3 text-sm">
        {beforeSeq !== undefined ? (
          <Link href={base} className="text-accent hover:underline">
            Newest
          </Link>
        ) : null}
        {data.next_before_seq !== null ? (
          <Link href={`${base}&before=${data.next_before_seq}`} className="text-accent hover:underline">
            Older events
          </Link>
        ) : null}
      </div>
    </div>
  );
}
