import { Badge, Card, EmptyState } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import {
  bar,
  byDay,
  COLUMNS,
  dayHeading,
  days,
  type Entry,
  ENTRY_MOVES,
  ENTRY_STATUS,
  monthGrid,
  placement,
  timeOf,
} from "@/lib/calendar";
import { type Campaign, CAMPAIGN_STATUS, indent } from "@/lib/campaigns";
import { dateRange, dayLabel } from "@/lib/periods";
import type { PostMark } from "@/lib/publishing";

import { moveEntry } from "./actions";
import type { Names } from "./choices";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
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

function DemoBadge({ realm }: { realm: string }) {
  if (realm === "live") return null;
  return <Badge tone="warning">{realm === "demo" ? "Demo" : "Test"}</Badge>;
}

/** An entry as a link to its page; the accessible name says when, where and what. */
function EntryLink({ e, href, compact = false, mark }: { e: Entry; href: string; compact?: boolean; mark?: PostMark }) {
  const cancelled = e.status === "cancelled";
  return (
    <Link
      href={href}
      aria-label={`${timeOf(e)} ${e.topic}, ${placement(e)}, ${ENTRY_STATUS[e.status].label}${mark ? `, ${mark.label}` : ""}${e.data_realm === "demo" ? ", demo" : ""}`}
      className={`block rounded px-1 py-0.5 text-[12px] hover:bg-surface-muted focus-visible:outline-2 focus-visible:outline-focus ${cancelled ? "text-fg-muted line-through" : ""}`}
    >
      <span className="tabular-nums text-fg-muted">{timeOf(e)}</span> {e.topic}
      {compact ? null : <span className="block text-fg-muted">{placement(e)}</span>}
      {e.data_realm !== "live" ? <span className="ml-1 text-warning">(demo)</span> : null}
      <PostMarker mark={mark} />
    </Link>
  );
}

export function MonthView({
  anchor,
  today,
  entries,
  href,
  marks = NO_MARKS,
}: {
  anchor: string;
  today: string;
  entries: Entry[];
  href: (id: string) => string;
  marks?: Marks;
}) {
  const month = anchor.slice(0, 7);
  const map = byDay(entries);
  return (
    <div className="overflow-x-auto">
      <table className="w-full table-fixed border-collapse text-left">
        <caption className="sr-only">Entries by day</caption>
        <thead>
          <tr>
            {WEEKDAYS.map((d) => (
              <th key={d} scope="col" className="border-b border-border px-1 py-1 text-[12px] font-medium text-fg-muted">
                {d}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {monthGrid(anchor).map((week) => (
            <tr key={week[0]}>
              {week.map((day) => {
                const list = map.get(day) ?? [];
                const inMonth = day.slice(0, 7) === month;
                return (
                  <td
                    key={day}
                    aria-label={`${dayLabel(day)}${list.length ? `, ${list.length} ${list.length === 1 ? "entry" : "entries"}` : ""}`}
                    className={`h-24 border border-border p-1 align-top ${inMonth ? "" : "bg-surface-muted"}`}
                  >
                    <div className={`mb-1 text-[12px] tabular-nums ${day === today ? "font-semibold text-accent" : inMonth ? "" : "text-fg-muted"}`}>
                      {Number(day.slice(8))}
                      {day === today ? <span className="sr-only"> (today)</span> : null}
                    </div>
                    <ul className="flex flex-col gap-0.5">
                      {list.map((e) => (
                        <li key={e.id}>
                          <EntryLink e={e} href={href(e.id)} compact mark={marks.get(e.id)} />
                        </li>
                      ))}
                    </ul>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function WeekView({
  start,
  end,
  today,
  entries,
  href,
  marks = NO_MARKS,
}: {
  start: string;
  end: string;
  today: string;
  entries: Entry[];
  href: (id: string) => string;
  marks?: Marks;
}) {
  const map = byDay(entries);
  return (
    <div className="grid gap-3 md:grid-cols-7">
      {days(start, end).map((day) => {
        const list = map.get(day) ?? [];
        return (
          <section key={day} aria-label={dayLabel(day)} className="flex min-h-32 flex-col gap-1 rounded-md border border-border p-2">
            <h3 className={`text-[13px] font-medium ${day === today ? "text-accent" : ""}`}>
              {dayHeading(day)}
              {day === today ? <span className="sr-only"> (today)</span> : null}
            </h3>
            {list.length === 0 ? <p className="text-[12px] text-fg-muted">Nothing planned</p> : null}
            <ul className="flex flex-col gap-1">
              {list.map((e) => (
                <li key={e.id} className="flex flex-col gap-0.5">
                  <EntryLink e={e} href={href(e.id)} mark={marks.get(e.id)} />
                  <span className="px-1">
                    <Badge tone={ENTRY_STATUS[e.status].tone}>{ENTRY_STATUS[e.status].label}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

export function ListView({
  entries,
  names,
  href,
  marks = NO_MARKS,
}: {
  entries: Entry[];
  names: Names;
  href: (id: string) => string;
  marks?: Marks;
}) {
  if (entries.length === 0) {
    return (
      <Card>
        <EmptyState title="Nothing planned this month">Plan an entry with the form, or move to another month.</EmptyState>
      </Card>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13px]">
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
              <th scope="row" className="py-1.5 pr-3 text-left font-normal">
                <Link href={href(e.id)} className="text-accent hover:underline">
                  {e.topic}
                </Link>{" "}
                <DemoBadge realm={e.data_realm} />
              </th>
              <td className="py-1.5 pr-3">{placement(e)}</td>
              <td className="py-1.5 pr-3">
                <Badge tone={ENTRY_STATUS[e.status].tone}>{ENTRY_STATUS[e.status].label}</Badge>
                <PostMarker mark={marks.get(e.id)} />
              </td>
              <td className="py-1.5 pr-3">{names.objective.get(e.objective_id) ?? "Unknown"}</td>
              <td className="py-1.5 pr-3">{names.kpi.get(e.kpi_key) ?? e.kpi_key}</td>
              <td className="py-1.5">{e.campaign_id ? (names.campaign.get(e.campaign_id) ?? "Unknown") : "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Columns by status. Moving is a button per allowed move; cancelling (which needs a reason)
 * is on the entry's page. */
export function Board({ entries, org, brand, href }: { entries: Entry[]; org: string; brand: string; href: (id: string) => string }) {
  return (
    <div className="grid gap-3 lg:grid-cols-5">
      {COLUMNS.map((status) => {
        const list = entries.filter((e) => e.status === status);
        return (
          <section key={status} aria-label={`${ENTRY_STATUS[status].label} (${list.length})`} className="flex flex-col gap-2 rounded-md bg-surface-muted p-2">
            <h3 className="text-[13px] font-medium">
              {ENTRY_STATUS[status].label} <span className="text-fg-muted tabular-nums">{list.length}</span>
            </h3>
            {list.map((e) => (
              <Card key={e.id} role="article" aria-label={e.topic} className="flex flex-col gap-1.5 p-2">
                <Link href={href(e.id)} className="text-[13px] font-medium text-accent hover:underline">
                  {e.topic}
                </Link>
                <p className="text-[12px] text-fg-muted">
                  {dayLabel(e.planned_local.slice(0, 10))}, {timeOf(e)} · {placement(e)}
                </p>
                <DemoBadge realm={e.data_realm} />
                <div className="flex flex-wrap gap-1.5">
                  {ENTRY_MOVES[e.status]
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
      <div aria-hidden="true" className="relative ml-[40%] h-5 border-b border-border text-[12px] text-fg-muted">
        {months.map((m) => {
          const at = bar(m, m, start, end);
          return (
            <span key={m} className="absolute" style={{ left: `${at?.left ?? 0}%` }}>
              {dayLabel(m).split(" ").slice(1).join(" ")}
            </span>
          );
        })}
      </div>
      <ul className="flex flex-col gap-1.5">
        {shown.map(({ c, place }) => (
          <li key={c.id} className="flex items-center gap-2">
            <div className={`w-[40%] shrink-0 text-[13px] ${indent(c.depth)}`}>
              <span className="font-medium">{c.name}</span>{" "}
              <span className="text-fg-muted">
                · {dateRange(c.start_date, c.end_date)} · {CAMPAIGN_STATUS[c.status].label} · {counts.get(c.id) ?? 0}{" "}
                {(counts.get(c.id) ?? 0) === 1 ? "entry" : "entries"} this quarter
              </span>
            </div>
            <div aria-hidden="true" className="relative h-4 flex-1 rounded bg-surface-muted">
              <div
                className={`absolute h-4 rounded ${c.status === "active" ? "bg-accent" : "bg-fg-muted/40"}`}
                style={{ left: `${place!.left}%`, width: `${place!.width}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
      <p className="text-[12px] text-fg-muted">
        {loose} {loose === 1 ? "entry" : "entries"} this quarter outside any campaign.
      </p>
    </div>
  );
}
