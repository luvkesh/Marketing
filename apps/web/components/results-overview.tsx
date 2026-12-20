import { Badge, Card, EmptyState } from "@mos/ui";
import Link from "next/link";

import { ChangeBadge } from "@/components/change-badge";
import { KpiName } from "@/components/kpi-name";
import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { formatDay } from "@/lib/budgets";
import { plainReason } from "@/lib/comparisons";
import { formatMetric } from "@/lib/metrics";
import { kpiName } from "@/lib/kpi-names";
import { WINDOWS, windowOf } from "@/lib/commercial";
import { realmOf } from "@/lib/sales";

/**
 * The Results page opens on the brand's key numbers: the last 7, 30 or 90 full days against
 * the same number of days before. The numbers its goals track come first. Each one links
 * to its trend below.
 */
export async function ResultsOverview({
  org,
  brand,
  query,
}: {
  org: string;
  brand: string;
  query: Record<string, string | undefined>;
}) {
  const days = windowOf(query.days);
  const realm = realmOf(query.sample === "1" ? "demo" : "live");
  const base = `/o/${org}/b/${brand}/analytics`;
  const client = await api(base);
  const found = await client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/overview", {
      params: { path: { org_id: org, brand_id: brand }, query: { days, realm } },
    })
    .then((r) => data(r, base));
  const here = (over: { days?: number; demo?: boolean }) => {
    const q = new URLSearchParams();
    q.set("days", String(over.days ?? days));
    if (over.demo ?? realm === "demo") q.set("sample", "1");
    return `${base}?${q.toString()}`;
  };
  const trendOf = (kpi: string) =>
    `${base}?${new URLSearchParams({ trend: kpi, by: days > 31 ? "week" : "day", from: found.first_day, to: found.last_day, data: realm }).toString()}#trend-heading`;
  return (
    <section aria-labelledby="overview-heading" className="mb-6 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="overview-heading" className="font-medium">
          Your key numbers
        </h2>
        {realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        <nav aria-label="Period" className="flex gap-3 text-sm">
          {WINDOWS.map((d) =>
            d === days ? (
              <span key={d} className="font-medium" aria-current="page">
                {d} days
              </span>
            ) : (
              <Link key={d} className="underline" href={here({ days: d })}>
                {d} days
              </Link>
            ),
          )}
        </nav>
        <Link className="text-sm underline" href={here({ demo: realm !== "demo" })}>
          {realm === "demo" ? "Show real numbers" : "Show sample numbers"}
        </Link>
      </div>
      <p className="text-[13px] text-fg-muted">
        {formatDay(found.first_day)} to {formatDay(found.last_day)}, against {formatDay(found.before_first_day)} to{" "}
        {formatDay(found.before_last_day)}. Full days only: today is not counted yet.
      </p>
      {found.items.length === 0 ? (
        <Card>
          <EmptyState title="No numbers to compare yet">
            Connect an account or upload readings, and your key numbers show here. Set a goal to choose which numbers
            come first.
          </EmptyState>
        </Card>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="overview">
          {found.items.map((i) => (
            <li key={i.kpi} className="min-w-0">
              <Card className="flex h-full flex-col gap-2" data-testid={`overview-${i.kpi}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm text-fg-muted">
                    <KpiName id={i.kpi} registryName={i.name} />
                  </h3>
                  {i.targeted ? <Badge tone="accent">Your goal</Badge> : null}
                </div>
                <MetricValue
                  value={i.now.value}
                  status={i.now.status}
                  unit={i.now.unit}
                  currency={i.now.currency ?? null}
                  classification={i.now.classification}
                  reason={i.now.reason}
                  provisional={i.now.provisional}
                  size="lg"
                />
                {i.now.status !== "ok" ? <span className="text-[13px]">{plainReason(i.now.reason)}</span> : null}
                <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-muted">
                  <ChangeBadge change={i.change} movement={i.movement} better={i.better} />
                  <span>
                    was{" "}
                    {i.before.status === "ok" && i.before.value != null
                      ? formatMetric(i.before.value, i.before.unit, i.before.currency ?? null)
                      : "not known"}
                  </span>
                </div>
                <Link className="mt-auto text-[13px] text-accent hover:underline" href={trendOf(i.kpi)}>
                  See it over time
                </Link>
              </Card>
            </li>
          ))}
        </ul>
      )}
      {found.on_money_page.length ? (
        <p className="text-[13px] text-fg-muted">
          Your goals also track money numbers ({found.on_money_page.map((k) => kpiName(k)).join(", ")}). They are
          worked out from your orders on the{" "}
          <Link className="underline" href={`/o/${org}/b/${brand}/money?days=${days}`}>
            Money page
          </Link>
          .
        </p>
      ) : null}
    </section>
  );
}
