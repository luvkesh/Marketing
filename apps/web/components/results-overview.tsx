import { Badge, EmptyState } from "@mos/ui";
import Link from "next/link";

import { FigureValue, KindNote, PairBars, WasLine } from "@/components/figure";
import { KpiDrops } from "@/components/kpi-drops";
import { KpiName } from "@/components/kpi-name";
import { api, data } from "@/lib/api";
import { formatDay } from "@/lib/budgets";
import { WINDOWS, windowOf } from "@/lib/commercial";
import { plainReason } from "@/lib/comparisons";
import { dropHref } from "@/lib/drops";
import { kpiName } from "@/lib/kpi-names";
import { overviewEmpty, partialCoverage } from "@/lib/results";
import { realmOf } from "@/lib/sales";

/**
 * The Results page opens on the brand's key numbers, the Apple Card way: the first one large on
 * the headline card, the rest as big-number tiles, each against the same number of days before.
 * The numbers its goals track come first. Each one links to its trend below.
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
  const params = { params: { path: { org_id: org, brand_id: brand }, query: { days, realm } } };
  const [found, drops, sources] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/overview", params).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/drops", params).then((r) => data(r, base)),
    // Only to word the empty state by what is really connected.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/sources", { params: { path: { org_id: org, brand_id: brand } } })
      .then((r) => r.data ?? []),
  ]);
  const dropped = new Set(drops.drops.map((d) => d.kpi));
  const fixOf = (kpi: string) => dropHref(org, brand, kpi, { days, demo: realm === "demo" });
  const here = (over: { days?: number; demo?: boolean }) => {
    const q = new URLSearchParams();
    q.set("days", String(over.days ?? days));
    if (over.demo ?? realm === "demo") q.set("sample", "1");
    return `${base}?${q.toString()}`;
  };
  // The trend keeps this switch and period in the address, so the numbers here stay as they are.
  const trendOf = (kpi: string) => {
    const q = new URLSearchParams({ trend: kpi, by: days > 31 ? "week" : "day", from: found.first_day, to: found.last_day, data: realm });
    q.set("days", String(days));
    if (realm === "demo") q.set("sample", "1");
    return `${base}?${q.toString()}#trend-heading`;
  };
  const [first, ...rest] = found.items;
  const empty = overviewEmpty(realm, sources);
  return (
    <section aria-labelledby="overview-heading" className="mb-10 flex flex-col gap-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-3">
            <h2 id="overview-heading" className="text-2xl font-semibold tracking-tight">
              Your key numbers
            </h2>
            {realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          </div>
          <p className="text-[0.8125rem] text-fg-muted">
            {formatDay(found.first_day)} to {formatDay(found.last_day)}, against {formatDay(found.before_first_day)} to{" "}
            {formatDay(found.before_last_day)}. Full days only.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <nav aria-label="Period" className="mos-segmented">
            {WINDOWS.map((d) =>
              d === days ? (
                <span key={d} aria-current="page">
                  {d} days
                </span>
              ) : (
                <Link key={d} href={here({ days: d })}>
                  {d} days
                </Link>
              ),
            )}
          </nav>
          <nav aria-label="Numbers" className="mos-segmented">
            {realm === "demo" ? <Link href={here({ demo: false })}>Real</Link> : <span aria-current="page">Real</span>}
            {realm === "demo" ? <span aria-current="page">Sample</span> : <Link href={here({ demo: true })}>Sample</Link>}
          </nav>
        </div>
      </div>
      <KpiDrops org={org} brand={brand} found={drops} />
      {!first ? (
        // The empty state is its own tile: no figure tile around it (no box inside a box).
        <EmptyState title={empty.title}>
          <span className="flex flex-col gap-2">
            <span>{empty.body}</span>
            {empty.next === "sample" ? (
              <Link className="text-accent hover:underline" href={here({ demo: true })}>
                See the sample numbers <span aria-hidden="true">›</span>
              </Link>
            ) : empty.next === "real" ? (
              <Link className="text-accent hover:underline" href={here({ demo: false })}>
                See the real numbers <span aria-hidden="true">›</span>
              </Link>
            ) : (
              <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/integrations`}>
                Connected accounts <span aria-hidden="true">›</span>
              </Link>
            )}
          </span>
        </EmptyState>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" data-testid="overview">
          {[first, ...rest].map((i, n) => (
            <li key={i.kpi} className={n === 0 ? "min-w-0 sm:col-span-2" : "min-w-0"}>
              <article
                className={n === 0 ? "mos-card-hero flex h-full flex-col gap-3" : "mos-figure h-full"}
                data-testid={`overview-${i.kpi}`}
                aria-label={kpiName(i.kpi, i.name)}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="mos-figure-label">
                    <KpiName id={i.kpi} registryName={i.name} />
                  </h3>
                  {i.targeted ? <Badge tone="accent">Your goal</Badge> : null}
                </div>
                <FigureValue v={i.now} />
                {i.now.status !== "ok" ? <span className="text-[0.8125rem] text-fg-muted">{plainReason(i.now.reason)}</span> : null}
                {partialCoverage(found.days, i.days_with_data) ? (
                  <span className="text-[0.8125rem] text-fg-muted" data-testid={`partial-${i.kpi}`}>
                    {partialCoverage(found.days, i.days_with_data)}
                  </span>
                ) : null}
                <WasLine c={i} days={days} />
                <PairBars now={i.now} before={i.before} label={`Last ${days} days against the ${days} days before`} />
                <KindNote v={i.now} />
                <span className="mt-auto flex flex-wrap items-center gap-x-4 gap-y-1 pt-1 text-[0.8125rem] font-medium">
                  {dropped.has(i.kpi) ? (
                    <Link className="mos-drop-go" href={fixOf(i.kpi)} data-testid={`fix-${i.kpi}`}>
                      Fix this<span className="sr-only">: {kpiName(i.kpi, i.name)}</span>{" "}
                      <span aria-hidden="true">›</span>
                    </Link>
                  ) : null}
                  <Link className="text-accent hover:underline" href={trendOf(i.kpi)}>
                    See it over time<span className="sr-only">: {kpiName(i.kpi, i.name)}</span>{" "}
                    <span aria-hidden="true">›</span>
                  </Link>
                </span>
              </article>
            </li>
          ))}
        </ul>
      )}
      {found.on_money_page.length ? (
        <p className="text-[0.8125rem] text-fg-muted">
          Your goals also track money numbers ({found.on_money_page.map((k) => kpiName(k)).join(", ")}). They are
          worked out from your orders on the{" "}
          <Link className="text-accent" href={`/o/${org}/b/${brand}/money?days=${days}`}>
            Money page
          </Link>
          .
        </p>
      ) : null}
    </section>
  );
}
