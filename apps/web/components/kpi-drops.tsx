import { Badge, Disclosure } from "@mos/ui";
import Link from "next/link";

import { Art } from "@/components/art";
import { ChangeBadge } from "@/components/change-badge";
import { formatDay } from "@/lib/budgets";
import { type Drops, channelLabel, dropHref } from "@/lib/drops";
import { formatMetric } from "@/lib/metrics";
import { kpiName } from "@/lib/kpi-names";

/**
 * The numbers that fell, at the top of Results (owner's video note 10): each row goes straight to
 * its fix screen. The API decides what counts as a drop (`dips@1`: ten percent or more the worse
 * way, or an unusual worse day); nothing shows when nothing fell.
 */
export function KpiDrops({ org, brand, found }: { org: string; brand: string; found: Drops }) {
  const demo = found.realm === "demo";
  // An unusual day of a number already listed as a drop adds nothing: one row per number.
  const listed = new Set(found.drops.map((d) => d.kpi));
  const seen = new Set<string>();
  const days = found.unusual_days.filter((u) => {
    const key = `${u.kpi}/${u.channel}`;
    if (listed.has(u.kpi) || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const count = found.drops.length + days.length;
  if (!count) return null;
  const rows = dropRows(org, brand, found, days, demo);
  // Up to six show in full; more than that shows the first four (two rows on a wide screen).
  const shown = rows.length > 6 ? 4 : rows.length;
  return (
    <section aria-labelledby="drops-heading" className="mos-drops" data-testid="drops">
      <div className="flex flex-wrap items-center gap-3">
        <Art name="bell" size={40} />
        <div className="flex min-w-0 flex-col">
          <h2 id="drops-heading" className="text-lg font-semibold tracking-tight">
            {count === 1 ? "One number dropped" : `${count} numbers dropped`}
          </h2>
          <p className="text-[13px] text-fg-muted">Open one to see where it fell and what you can do about it.</p>
        </div>
        {demo ? <Badge tone="warning">Demo data</Badge> : null}
      </div>
      {/* A long list waits behind "Show all", so the key numbers below stay near the top on a phone. */}
      <ul className="mos-drops-list">{rows.slice(0, shown)}</ul>
      {rows.length > shown ? (
        <Disclosure label={`Show all ${rows.length}`} openLabel="Show fewer">
          <ul className="mos-drops-list">{rows.slice(shown)}</ul>
        </Disclosure>
      ) : null}
    </section>
  );
}

/** One row per drop, then one per unusual day; each goes to its fix screen. */
function dropRows(org: string, brand: string, found: Drops, days: Drops["unusual_days"], demo: boolean) {
  return [
    ...found.drops.map((d) => (
      <li key={d.kpi} className="min-w-0">
        <Link
          className="mos-drop"
          href={dropHref(org, brand, d.kpi, { days: found.days, demo })}
          data-testid={`drop-${d.kpi}`}
        >
          <span className="mos-drop-mark" aria-hidden="true">
            ↓
          </span>
          <span className="flex min-w-0 flex-col gap-1">
            <span className="mos-drop-name">
              {kpiName(d.kpi, d.name)}
              {d.targeted ? <span className="sr-only"> (your goal)</span> : null}
            </span>
            <span className="flex flex-wrap items-center gap-2">
              <ChangeBadge change={d.change} movement={d.movement} better={false} />
              <span className="mos-drop-note">
                {d.severity === "big" ? "A big drop" : "A drop"} on the {found.days} days before
                {d.targeted ? " · your goal" : ""}
              </span>
            </span>
          </span>
          <span className="mos-drop-go">
            Fix it <span aria-hidden="true">›</span>
          </span>
        </Link>
      </li>
    )),
    ...days.map((u) => (
      <li key={u.anomaly_id} className="min-w-0">
        <Link
          className="mos-drop"
          href={dropHref(org, brand, u.kpi, { days: found.days, demo, channel: u.channel })}
          data-testid={`drop-day-${u.kpi}`}
        >
          <span className="mos-drop-mark" aria-hidden="true">
            !
          </span>
          <span className="flex min-w-0 flex-col gap-1">
            <span className="mos-drop-name">
              {kpiName(u.kpi, u.name)} · {channelLabel(u.channel)}
            </span>
            <span className="mos-drop-note">
              Unusually {u.direction === "down" ? "low" : "high"} on {formatDay(u.day)}:{" "}
              {formatMetric(u.value, u.unit, u.currency ?? null)}, usually{" "}
              {formatMetric(u.expected_low, u.unit, u.currency ?? null)} to{" "}
              {formatMetric(u.expected_high, u.unit, u.currency ?? null)}
            </span>
          </span>
          <span className="mos-drop-go">
            Fix it <span aria-hidden="true">›</span>
          </span>
        </Link>
      </li>
    )),
  ];
}
