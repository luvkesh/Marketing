import { Badge, InlineAlert, PageHeader } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChangeBadge } from "@/components/change-badge";
import { ChannelIcon } from "@/components/channel-icon";
import { ChannelLogo, hasChannelLogo } from "@/components/channel-logo";
import { FigureValue, KindNote, PairBars, WasLine } from "@/components/figure";
import { api, data } from "@/lib/api";
import { formatDay } from "@/lib/budgets";
import { WINDOWS, windowOf } from "@/lib/commercial";
import { plainReason } from "@/lib/comparisons";
import { channelLabel, channelLogoKey, dropHref, fixArt, fixBrand, fixHref } from "@/lib/drops";
import { kpiName } from "@/lib/kpi-names";
import { formatMetric } from "@/lib/metrics";
import { realmOf } from "@/lib/sales";
import { dateTime } from "@/lib/when";

import { lookedAt } from "./actions";

export const metadata: Metadata = { title: "Fix a drop" };

const CHANNEL = /^[a-z0-9_.:-]{1,40}$/;

/**
 * The fix screen for one number that dropped (owner's video note 10: "address and fix issues when
 * KPIs drop ... directly from reports to action screen"). It shows the number against the period
 * before, where it fell (per channel, worst first), whether the readings themselves are thin or
 * late, and suggested fixes, each a card that opens the page where the work is done. The API picks
 * the fixes from a fixed playbook (`dips@1`); they are places to start, not a found cause.
 */
export default async function FixDrop({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; kpi: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand, kpi } = await params;
  const query = await searchParams;
  const days = windowOf(query.days);
  const demo = query.sample === "1";
  const realm = realmOf(demo ? "demo" : "live");
  const channel = query.channel && CHANNEL.test(query.channel) ? query.channel : undefined;
  const path = dropHref(org, brand, kpi, { days, demo, channel }).split("?")[0]!;
  const client = await api(path);
  const d = await client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/drops/{kpi}", {
      params: { path: { org_id: org, brand_id: brand, kpi }, query: { days, realm, channel } },
    })
    .then((r) => data(r, path));
  const name = kpiName(d.kpi, d.name);
  const results = `/o/${org}/b/${brand}/analytics?days=${days}${demo ? "&sample=1" : ""}`;
  const here = (over: { days?: number; channel?: string | null }) =>
    dropHref(org, brand, kpi, {
      days: over.days ?? days,
      demo,
      channel: over.channel === undefined ? channel : over.channel,
    });
  const thinner = d.days_with_data < d.days_with_data_before;
  const fell = d.severity !== null;

  return (
    <>
      <PageHeader
        title={`Fix a drop: ${name}${channel ? ` on ${channelLabel(channel)}` : ""}`}
        description="Where the number fell, whether the readings are complete, and what you can do about it. Every fix opens the page where you do it; nothing changes until you do."
      />
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <Link className="text-[13px] font-medium text-accent hover:underline" href={results}>
          <span aria-hidden="true">‹ </span>Back to Results
        </Link>
        <div className="flex flex-wrap items-center gap-2">
          {demo ? <Badge tone="warning">Demo data</Badge> : null}
          <nav aria-label="Period" className="mos-segmented">
            {WINDOWS.map((n) =>
              n === days ? (
                <span key={n} aria-current="page">
                  {n} days
                </span>
              ) : (
                <Link key={n} href={here({ days: n })}>
                  {n} days
                </Link>
              ),
            )}
          </nav>
        </div>
      </div>

      {/* Phones read the number, then what to do, then the detail; wide screens put the fixes beside both. */}
      <div className="grid gap-6 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] xl:grid-rows-[auto_1fr]">
        <div className="flex min-w-0 flex-col gap-6 xl:col-start-1 xl:row-start-1">
          <article className="mos-card-hero flex flex-col gap-3" aria-label={name} data-testid="drop-hero">
            <span className="mos-figure-label">
              {name}
              {channel ? ` · ${channelLabel(channel)}` : ""} · last {days} days
            </span>
            <FigureValue v={d.now} />
            {d.now.status !== "ok" ? <span className="text-[13px] text-fg-muted">{plainReason(d.now.reason)}</span> : null}
            <WasLine c={d} days={days} />
            <PairBars now={d.now} before={d.before} label={`Last ${days} days against the ${days} days before`} />
            <KindNote v={d.now} />
            <span className="text-[13px] text-fg-muted">
              {formatDay(d.first_day)} to {formatDay(d.last_day)}, against {formatDay(d.before_first_day)} to{" "}
              {formatDay(d.before_last_day)}.
            </span>
          </article>
          {!fell && d.change.status !== "ok" ? (
            <InlineAlert tone="info" title="Not enough readings to tell whether it dropped">
              {d.now.status !== "ok"
                ? "There are no readings for these days to compare."
                : d.before.status !== "ok"
                  ? `There are no readings for the ${days} days before to compare with.`
                  : plainReason(d.change.reason)}{" "}
              Missing days are never counted as zero.
            </InlineAlert>
          ) : !fell ? (
            d.unusual_days.length ? (
              <InlineAlert tone="warning" title="Steady over the period, with an unusual day">
                Over the {days} days it did not move its worse way by 10% or more, but{" "}
                {d.unusual_days.length === 1 ? "one day was" : `${d.unusual_days.length} days were`} unusually{" "}
                {d.unusual_days[0]!.direction === "down" ? "low" : "high"}. See below.
              </InlineAlert>
            ) : (
              <InlineAlert tone="success" title="This number did not drop in this period">
                It did not move its worse way by 10% or more. These fixes still help it grow.
              </InlineAlert>
            )
          ) : null}
          {thinner || d.late_sources.length ? (
            <InlineAlert tone="warning" title="Check the readings first">
              <ul className="list-disc pl-5">
                {thinner ? (
                  <li>
                    Readings cover {d.days_with_data} of {days} days now, against {d.days_with_data_before} before. Days
                    with no readings are not counted as zero, so part of the drop may be missing data.
                  </li>
                ) : null}
                {d.late_sources.map((s) => (
                  <li key={s.name}>
                    {s.name}
                    {s.channel ? ` (${channelLabel(s.channel)})` : ""}:{" "}
                    {s.freshness === "never_synced"
                      ? "no readings have arrived yet."
                      : `late, last synced ${s.last_synced_at ? dateTime(s.last_synced_at, d.time_zone) : "a while ago"}.`}
                  </li>
                ))}
              </ul>
            </InlineAlert>
          ) : null}

        </div>

        <section
          aria-labelledby="fixes-heading"
          className="flex min-w-0 flex-col gap-3 xl:col-start-2 xl:row-span-2 xl:row-start-1"
        >
          <div className="flex items-center gap-3">
            <Art name="lightbulb" size={40} />
            <div className="flex flex-col">
              <h2 id="fixes-heading" className="text-lg font-semibold tracking-tight">
                What you can do
              </h2>
              <p className="text-[13px] text-fg-muted">
                {d.worst_channel && !channel
                  ? `Chosen for ${name.toLowerCase()} and for ${channelLabel(d.worst_channel)}, where it fell most.`
                  : `Chosen for ${name.toLowerCase()}.`}{" "}
                Places to start, not a found cause.
              </p>
            </div>
          </div>
          <ul className="mos-fix-grid" data-testid="fixes">
            {d.fixes.map((f, n) => (
              <li key={f.key} className="min-w-0">
                <Link
                  className="mos-fix h-full"
                  href={fixHref(org, brand, f.page)}
                  data-first={n === 0 ? "" : undefined}
                  data-testid={`fix-${f.key}`}
                >
                  {fixBrand(f.key) ? (
                    <ChannelLogo channel={fixBrand(f.key) ?? ""} size={56} className="mos-fix-icon" />
                  ) : (
                    <Art name={fixArt(f.key)} size={56} className="mos-fix-icon" />
                  )}
                  <span className="flex min-w-0 flex-col">
                    <span className="mos-fix-title">{f.title}</span>
                    <span className="mos-fix-why">{f.why}</span>
                    <span className="mos-fix-go">
                      {n === 0 ? "Start here" : "Open"} <span aria-hidden="true">›</span>
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          <ul className="mt-2 flex flex-col gap-1 text-[12px] text-fg-muted">
            {d.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </section>

        <div className="flex min-w-0 flex-col gap-6 xl:col-start-1 xl:row-start-2">
          {d.channels.length ? (
            <section aria-labelledby="where-heading" className="flex flex-col gap-3">
              <h2 id="where-heading" className="text-lg font-semibold tracking-tight">
                Where it fell
              </h2>
              <ul className="mos-ledger" data-testid="channels">
                {d.channels.map((m, n) => (
                  <li key={m.channel} className="mos-ledger-row">
                    {hasChannelLogo(channelLogoKey(m.channel)) ? (
                      // Google, Meta and the other platforms show their own logo on their own colour.
                      <ChannelLogo channel={channelLogoKey(m.channel)} size={36} tile />
                    ) : (
                      <span className="mos-ledger-mark" data-hue={String((n % 5) + 1)} aria-hidden="true">
                        <ChannelIcon channel={m.channel} className="size-4" />
                      </span>
                    )}
                    <span className="flex min-w-0 flex-col">
                      <Link className="mos-ledger-name hover:underline" href={here({ channel: m.channel })}>
                        {channelLabel(m.channel)}
                      </Link>
                      <span className="mos-ledger-note">
                        {m.before.status === "ok" && m.before.value != null
                          ? `from ${formatMetric(m.before.value, m.before.unit, m.before.currency ?? null)}`
                          : "no number for the days before"}
                        {m.channel === d.worst_channel ? " · fell most" : ""}
                      </span>
                    </span>
                    <span className="flex flex-col items-end gap-1">
                      <span className="mos-ledger-amount">
                        <FigureValue v={m.now} className="" />
                      </span>
                      <ChangeBadge change={m.change} movement={m.movement} better={m.better} />
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : channel ? (
            <Link className="text-[13px] font-medium text-accent hover:underline" href={here({ channel: null })}>
              See every channel <span aria-hidden="true">›</span>
            </Link>
          ) : null}

          {d.unusual_days.length ? (
            <section aria-labelledby="unusual-heading" className="flex flex-col gap-3">
              <h2 id="unusual-heading" className="text-lg font-semibold tracking-tight">
                Unusual days
              </h2>
              <ul className="mos-ledger">
                {d.unusual_days.map((u) => (
                  <li key={u.anomaly_id} className="mos-ledger-row">
                    <span className="mos-ledger-mark" data-hue="2" aria-hidden="true">
                      !
                    </span>
                    <span className="flex min-w-0 flex-col">
                      <span className="mos-ledger-name">
                        {formatDay(u.day)} on {channelLabel(u.channel)}
                      </span>
                      <span className="mos-ledger-note">
                        {formatMetric(u.value, u.unit, u.currency ?? null)}, usually{" "}
                        {formatMetric(u.expected_low, u.unit, u.currency ?? null)} to{" "}
                        {formatMetric(u.expected_high, u.unit, u.currency ?? null)}
                      </span>
                    </span>
                    <ActionForm
                      action={lookedAt.bind(null, org, brand, u.anomaly_id, path)}
                      submitLabel="I've looked at it"
                      pendingLabel="Saving…"
                      variant="secondary"
                    />
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>

      </div>
    </>
  );
}
