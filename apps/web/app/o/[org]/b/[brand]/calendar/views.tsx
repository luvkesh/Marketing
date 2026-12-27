import { Badge, Card, EmptyState } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { ChannelTile } from "@/components/channel-logo";
import {
  bar,
  COLUMNS,
  days,
  type Entry,
  ENTRY_STATUS,
  entryMoves,
  placement,
  timeOf,
} from "@/lib/calendar";
import { STATUS_ICON } from "@/lib/calendar-icons";
import { isOverdue, TIME_PASSED } from "@/lib/calendar-past";
import { type Campaign, CAMPAIGN_STATUS, indent } from "@/lib/campaigns";
import { dateRange, dayLabel } from "@/lib/periods";
import type { PostMark } from "@/lib/publishing";

import { moveEntry } from "./actions";
import type { Names } from "./choices";

type Marks = ReadonlyMap<string, PostMark>;
const NO_MARKS: Marks = new Map();

/** The entry's posts, as one marker (scheduled, posted, or needing a person). */
function PostMarker({ mark }: { mark: PostMark | undefined }) {
  if (!mark) return null;
  return (
    <span className="ml-1 inline-block" data-testid="post-mark">
      <Badge tone={mark.tone}>{mark.label}</Badge>
    </span>
  );
}

/** A planned entry whose time passed: the same "Time passed" tag as the Month and Week chips. */
function PassedBadge({ e, now, mark }: { e: Entry; now: string | undefined; mark?: PostMark }) {
  if (now === undefined || !isOverdue(e, now, mark)) return null;
  return <Badge tone="warning">{TIME_PASSED}</Badge>;
}

function DemoBadge({ realm }: { realm: string }) {
  if (realm === "live") return null;
  return <Badge tone="warning">{realm === "demo" ? "Demo" : "Test"}</Badge>;
}

export function ListView({
  entries,
  names,
  href,
  marks = NO_MARKS,
  now,
}: {
  entries: Entry[];
  names: Names;
  href: (id: string) => string;
  marks?: Marks;
  /** The brand's wall clock now (lib/calendar-past nowIn): planned entries before it show as missed. */
  now?: string;
}) {
  if (entries.length === 0) {
    return (
      <Card>
        <EmptyState title="Nothing planned this month">Plan an entry with the form, or move to another month.</EmptyState>
      </Card>
    );
  }
  const goal = (e: Entry) => names.objective.get(e.objective_id) ?? "Unknown";
  const campaign = (e: Entry) => (e.campaign_id ? (names.campaign.get(e.campaign_id) ?? "Unknown") : "-");
  return (
    <>
      {/* A phone has no room for seven columns: each entry is a short stacked card instead. */}
      <ul aria-label="Entries in time order" className="flex flex-col divide-y divide-border text-[0.8125rem] sm:hidden">
        {entries.map((e) => (
          <li key={e.id} className="flex min-w-0 flex-col gap-1 py-2.5">
            <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-fg-muted">
              <span className="tabular-nums">
                {dayLabel(e.planned_local.slice(0, 10))}, {timeOf(e)}
              </span>
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <ChannelTile channel={e.channel} size={18} />
                <span className="min-w-0 wrap-anywhere">{placement(e)}</span>
              </span>
            </p>
            <p className="min-w-0">
              <Link href={href(e.id)} dir="auto" className="font-medium text-accent wrap-anywhere hover:underline">
                {e.topic}
              </Link>{" "}
              <DemoBadge realm={e.data_realm} />
            </p>
            <p className="flex flex-wrap items-center gap-1">
              <Badge tone={ENTRY_STATUS[e.status].tone}>{ENTRY_STATUS[e.status].label}</Badge>
              <PassedBadge e={e} now={now} mark={marks.get(e.id)} />
              <PostMarker mark={marks.get(e.id)} />
            </p>
            <dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-2 text-fg-muted">
              <dt>Goal</dt>
              <dd className="wrap-anywhere text-fg">{goal(e)}</dd>
              <dt>Number</dt>
              <dd className="wrap-anywhere text-fg">{names.kpi.get(e.kpi_key) ?? e.kpi_key}</dd>
              <dt>Campaign</dt>
              <dd className="wrap-anywhere text-fg">{campaign(e)}</dd>
            </dl>
          </li>
        ))}
      </ul>
      <div className="hidden overflow-x-auto sm:block">
        <table className="w-full text-[0.8125rem]">
          <caption className="sr-only">Entries in time order</caption>
          <thead className="text-left text-fg-muted">
            <tr>
              <th className="py-1 pr-3 font-medium">When</th>
              <th className="py-1 pr-3 font-medium">Topic</th>
              <th className="py-1 pr-3 font-medium">Where</th>
              <th className="py-1 pr-3 font-medium">Status</th>
              <th className="py-1 pr-3 font-medium">Goal</th>
              <th className="py-1 pr-3 font-medium">Number to track</th>
              <th className="py-1 font-medium">Campaign</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {entries.map((e) => (
              <tr key={e.id}>
                <td className="py-1.5 pr-3 tabular-nums whitespace-nowrap">
                  {dayLabel(e.planned_local.slice(0, 10))}, {timeOf(e)}
                </td>
                {/* A long topic wraps (even a word with no spaces) and leaves room for the columns after it. */}
                <th scope="row" className="max-w-[22rem] py-1.5 pr-3 text-left font-normal [overflow-wrap:anywhere]">
                  <Link href={href(e.id)} dir="auto" className="text-accent hover:underline">
                    {e.topic}
                  </Link>{" "}
                  <DemoBadge realm={e.data_realm} />
                </th>
                <td className="py-1.5 pr-3">
                  <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                    <ChannelTile channel={e.channel} size={18} />
                    {placement(e)}
                  </span>
                </td>
                <td className="py-1.5 pr-3">
                  <span className="inline-flex flex-wrap gap-1">
                    <Badge tone={ENTRY_STATUS[e.status].tone}>{ENTRY_STATUS[e.status].label}</Badge>
                    <PassedBadge e={e} now={now} mark={marks.get(e.id)} />
                  </span>
                  <PostMarker mark={marks.get(e.id)} />
                </td>
                <td className="py-1.5 pr-3">{goal(e)}</td>
                <td className="py-1.5 pr-3">{names.kpi.get(e.kpi_key) ?? e.kpi_key}</td>
                <td className="py-1.5">{campaign(e)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

/** Columns by status. Moving is a button per allowed move (lib/calendar entryMoves: in
 * production and ready follow the work by themselves); cancelling (which needs a reason) is on
 * the entry's page. */
export function Board({
  entries,
  org,
  brand,
  href,
  canPlan,
  now,
  marks = NO_MARKS,
}: {
  entries: Entry[];
  org: string;
  brand: string;
  href: (id: string) => string;
  canPlan: boolean;
  /** The entries' posts (lib/publishing postMarks): an entry with a post is not missed. */
  marks?: Marks;
  /** The brand's wall clock now: planned entries before it show as missed. */
  now?: string;
}) {
  return (
    // Each column is at least 11rem wide (a card's buttons wrap), so all five fit the page; a
    // narrower screen scrolls the board sideways inside itself. The columns are not shaded
    // boxes: the cards are the only layer.
    <div className="grid gap-3 lg:grid-cols-[repeat(5,minmax(11rem,1fr))] lg:overflow-x-auto lg:pb-1">
      {COLUMNS.map((status) => {
        const list = entries.filter((e) => e.status === status);
        const Icon = STATUS_ICON[status];
        return (
          <section key={status} aria-label={`${ENTRY_STATUS[status].label} (${list.length})`} className="flex min-w-0 flex-col gap-2">
            <h3 className="flex items-center gap-1.5 text-[0.8125rem] font-medium">
              <span className="cal-key-icon" data-status={status}>
                <Icon aria-hidden="true" />
              </span>
              {ENTRY_STATUS[status].label} <span className="text-fg-muted tabular-nums">{list.length}</span>
            </h3>
            {list.map((e) => (
              <Card key={e.id} role="article" aria-label={e.topic} className="flex min-w-0 flex-col gap-1.5 p-3">
                <Link href={href(e.id)} dir="auto" className="text-[0.8125rem] font-medium text-accent hover:underline">
                  {e.topic}
                </Link>
                <p className="flex items-center gap-1.5 text-[0.75rem] text-fg-muted">
                  <ChannelTile channel={e.channel} size={18} />
                  <span>
                    {dayLabel(e.planned_local.slice(0, 10))}, {timeOf(e)} · {placement(e)}
                  </span>
                </p>
                {e.data_realm !== "live" || (now !== undefined && isOverdue(e, now, marks.get(e.id))) || marks.has(e.id) ? (
                  <div className="flex flex-wrap gap-1.5">
                    <DemoBadge realm={e.data_realm} />
                    <PassedBadge e={e} now={now} mark={marks.get(e.id)} />
                    <PostMarker mark={marks.get(e.id)} />
                  </div>
                ) : null}
                <div className="flex flex-wrap gap-1.5">
                  {(canPlan ? entryMoves(e.status, e.status === "in_production" || e.status === "ready" || marks.has(e.id)) : [])
                    .filter((m) => m.to !== "cancelled")
                    .map((m) => (
                      <ActionForm
                        key={m.to}
                        action={moveEntry.bind(null, org, brand, e.id, e.version, m.to)}
                        submitLabel={m.label}
                        variant="secondary"
                        className="flex flex-col gap-1"
                      />
                    ))}
                </div>
              </Card>
            ))}
          </section>
        );
      })}
    </div>
  );
}

/** Campaigns as bars across the quarter, with how many entries each has in it. */
export function Timeline({
  start,
  end,
  campaigns,
  entries,
  campaignsHref,
}: {
  start: string;
  end: string;
  campaigns: Campaign[];
  entries: Entry[];
  campaignsHref: string;
}) {
  const counts = new Map<string, number>();
  for (const e of entries) if (e.campaign_id && e.status !== "cancelled") counts.set(e.campaign_id, (counts.get(e.campaign_id) ?? 0) + 1);
  const loose = entries.filter((e) => !e.campaign_id && e.status !== "cancelled").length;
  const shown = campaigns.map((c) => ({ c, place: bar(c.start_date, c.end_date, start, end) })).filter((x) => x.place);
  const months = days(start, end).filter((d) => d.endsWith("-01"));
  if (shown.length === 0) {
    return (
      <Card>
        <EmptyState title="No campaigns in this quarter">
          <Link href={campaignsHref} className="text-accent hover:underline">
            Add campaigns
          </Link>{" "}
          to see them here.
        </EmptyState>
      </Card>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      {/* On a phone the months are short ("Oct") and each campaign's name sits above its bar. */}
      <div aria-hidden="true" className="relative h-5 border-b border-border text-[0.75rem] text-fg-muted sm:ml-[40%]">
        {months.map((m) => {
          const at = bar(m, m, start, end);
          const [, month, year] = dayLabel(m).split(" ");
          return (
            <span key={m} className="absolute whitespace-nowrap" style={{ left: `${at?.left ?? 0}%` }}>
              {month}
              <span className="hidden sm:inline"> {year}</span>
            </span>
          );
        })}
      </div>
      <ul className="flex flex-col gap-3 sm:gap-1.5">
        {shown.map(({ c, place }) => (
          <li key={c.id} className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-2">
            <div className={`min-w-0 text-[0.8125rem] wrap-anywhere sm:w-[40%] sm:shrink-0 ${indent(c.depth)}`}>
              <span dir="auto" className="font-medium">{c.name}</span>{" "}
              <span className="text-fg-muted">
                · {dateRange(c.start_date, c.end_date)} · {CAMPAIGN_STATUS[c.status].label} · {counts.get(c.id) ?? 0}{" "}
                {(counts.get(c.id) ?? 0) === 1 ? "entry" : "entries"} this quarter
              </span>
            </div>
            <div aria-hidden="true" className="relative h-4 w-full rounded bg-surface-muted sm:w-auto sm:flex-1">
              <div
                className={`absolute h-4 rounded ${c.status === "active" ? "bg-accent" : "bg-fg-muted/40"}`}
                style={{ left: `${place!.left}%`, width: `${place!.width}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
      <p className="text-[0.75rem] text-fg-muted">
        {loose} {loose === 1 ? "entry" : "entries"} this quarter outside any campaign.
      </p>
    </div>
  );
}
