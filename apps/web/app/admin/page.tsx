import { Badge, Button, Card, EmptyState, Field, Input, PageHeader } from "@mos/ui";
import Link from "next/link";
import { redirect } from "next/navigation";

import { Art } from "@/components/art";
import { ADMIN_SIGN_IN, adminApi } from "@/lib/admin";
import { type ArtName, pageArtStyle } from "@/lib/art";
import {
  TENANT_STATUS,
  type TenantFilter,
  agoText,
  filterTenants,
  parseFilter,
  sizeLine,
  spendText,
  statusCounts,
  tenantName,
} from "@/lib/tenants";

import { AdminRefused } from "./refused";

export const dynamic = "force-dynamic";

const FILTERS: { key: TenantFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "active", label: "Active" },
  { key: "suspended", label: "Suspended" },
  { key: "deleted", label: "Deleted" },
];

const when = (iso: string) =>
  new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

export default async function PlatformAdmin({
  searchParams,
}: {
  searchParams: Promise<{ status?: string; q?: string }>;
}) {
  const { status, q = "" } = await searchParams;
  const client = await adminApi();
  const [{ data: tenants, error, response }, { data: plans }] = await Promise.all([
    client.GET("/admin/v1/tenants"),
    client.GET("/admin/v1/plans"),
  ]);
  if (response.status === 401) redirect(ADMIN_SIGN_IN);
  if (tenants === undefined) return <AdminRefused error={error} />;
  const planName = new Map((plans ?? []).map((p) => [p.key, p.name]));
  const filter = parseFilter(status);
  const counts = statusCounts(tenants);
  const shown = filterTenants(tenants, filter, q);
  const here = (next: TenantFilter) => {
    const params = new URLSearchParams();
    if (next !== "all") params.set("status", next);
    if (q) params.set("q", q);
    const query = params.toString();
    return query ? `/admin?${query}` : "/admin";
  };
  const people = tenants.reduce((n, t) => n + t.members, 0);
  return (
    <main className="mx-auto max-w-6xl px-4 py-8" data-page-art="" style={pageArtStyle("building")}>
      <PageHeader
        title="Businesses"
        description="Every business on AutoGrow X. Open one to see its people, plan, usage, costs and audit trail, or to suspend it. Every change you make is recorded in that business's own audit log with your reason."
      />
      <section aria-label="At a glance" className="mb-6 flex flex-wrap gap-3">
        {(
          [
            { label: "Businesses", value: counts.all, art: "building" },
            { label: "Active", value: counts.active, art: "badge-check" },
            { label: "Suspended", value: counts.suspended, art: "circle-pause" },
            { label: "People in them", value: people, art: "users" },
          ] satisfies { label: string; value: number; art: ArtName }[]
        ).map((s) => (
          <div key={s.label} className="mos-glass-stat flex items-center gap-3">
            <Art name={s.art} size={44} eager />
            <div>
              <p className="text-[0.8125rem] text-fg-muted">{s.label}</p>
              <p className="text-2xl font-semibold tabular-nums">{s.value.toLocaleString("en-IN")}</p>
            </div>
          </div>
        ))}
      </section>
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <form method="get" className="flex flex-wrap items-end gap-3" role="search" aria-label="Find businesses">
          {filter !== "all" ? <input type="hidden" name="status" value={filter} /> : null}
          <Field id="q" label="Name or ID">
            <Input id="q" name="q" defaultValue={q} placeholder="Search businesses" />
          </Field>
          <Button type="submit" variant="secondary">
            Search
          </Button>
        </form>
        <nav aria-label="Status" className="mos-segmented">
          {FILTERS.map((f) =>
            f.key === filter ? (
              <span key={f.key} aria-current="page">
                {f.label} ({counts[f.key]})
              </span>
            ) : (
              <Link key={f.key} href={here(f.key)}>
                {f.label} ({counts[f.key]})
              </Link>
            ),
          )}
        </nav>
      </div>
      <Card className="overflow-x-auto p-0" role="region" aria-label="Businesses" tabIndex={0}>
        {shown.length === 0 ? (
          <div className="p-4">
            <EmptyState title={tenants.length === 0 ? "No businesses yet." : "No business matches."} />
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left">
              <tr>
                <th className="px-4 py-2">Business</th>
                <th className="px-4 py-2">Status</th>
                <th className="px-4 py-2">Plan</th>
                <th className="px-4 py-2">Size</th>
                <th className="px-4 py-2">AI cost this month</th>
                <th className="px-4 py-2">Last active</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {shown.map((t) => (
                <tr key={t.id} aria-label={tenantName(t.name)} className="align-top">
                  <td className="px-4 py-3">
                    <div className="flex items-start gap-3">
                      <Art name={t.status === "suspended" ? "circle-pause" : "shopping-bag"} size={34} small />
                      <div>
                        <Link href={`/admin/tenants/${t.id}`} className="font-medium text-accent hover:underline">
                          {tenantName(t.name)}
                        </Link>
                        <p className="text-[0.8125rem] text-fg-muted">Since {when(t.created_at)}</p>
                        {t.data_realm === "demo" ? <Badge tone="info">Demo data</Badge> : null}
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={TENANT_STATUS[t.status].tone}>{TENANT_STATUS[t.status].label}</Badge>
                    {t.purge_after ? (
                      <p className="mt-1 text-[0.8125rem] text-warning">Deletion scheduled: purged {when(t.purge_after)}</p>
                    ) : null}
                  </td>
                  <td className="px-4 py-3">
                    {t.plan_key ? (planName.get(t.plan_key) ?? t.plan_key) : "Not known"}
                    {t.plan_request ? (
                      <p className="mt-1">
                        <Badge tone="info">Wants {t.plan_request.name}</Badge>
                      </p>
                    ) : null}
                  </td>
                  <td className="px-4 py-3 text-fg-muted">{sizeLine(t)}</td>
                  <td className="px-4 py-3 tabular-nums">
                    <span className="inline-flex items-center gap-1.5">
                      <Art name="coins" size={20} small />
                      {spendText(t.ai_cost_month ?? [])}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-fg-muted">{agoText(t.last_activity_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </main>
  );
}
