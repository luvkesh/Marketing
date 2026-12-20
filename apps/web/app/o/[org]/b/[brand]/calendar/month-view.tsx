"use client";

import "@/app/calendar.css";

import { Plus } from "lucide-react";
import Link from "next/link";
import { type DragEvent, useOptimistic, useState, useTransition } from "react";

import { ChannelIcon } from "@/components/channel-icon";
import {
  byDay,
  channelColour,
  channelLabel,
  channelsOf,
  dayHeading,
  type Entry,
  ENTRY_STATUS,
  monthGrid,
  onDay,
  placement,
  shownInCell,
  timeOf,
} from "@/lib/calendar";
import type { FormState } from "@/lib/form";
import { dayLabel } from "@/lib/periods";
import type { PostMark } from "@/lib/publishing";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const DRAG_TYPE = "application/x-mos-calendar-entry";

type Marks = Readonly<Record<string, PostMark>>;
type Reschedule = (entry: string, version: number, plannedLocal: string) => Promise<FormState>;

const byTime = (a: Entry, b: Entry) => a.planned_local.localeCompare(b.planned_local);
const count = (n: number) => `${n} ${n === 1 ? "entry" : "entries"}`;

/** An entry as a coloured chip linking to its page; the accessible name says when, where and what. */
function Chip({
  e,
  href,
  mark,
  full = false,
  dragging = false,
  onDragStart,
  onDragEnd,
}: {
  e: Entry;
  href: string;
  mark?: PostMark;
  /** The phone's day list has room for the channel and the status in words. */
  full?: boolean;
  dragging?: boolean;
  onDragStart?: (event: DragEvent<HTMLAnchorElement>) => void;
  onDragEnd?: () => void;
}) {
  const status = ENTRY_STATUS[e.status];
  return (
    <Link
      href={href}
      aria-label={`${timeOf(e)} ${e.topic}, ${placement(e)}, ${status.label}${mark ? `, ${mark.label}` : ""}${e.data_realm === "demo" ? ", demo" : ""}`}
      title={`${timeOf(e)} · ${e.topic} · ${placement(e)} · ${status.label}${mark ? ` · ${mark.label}` : ""}`}
      className="cal-chip"
      data-channel={channelColour(e.channel)}
      data-status={e.status}
      data-dragging={dragging}
      draggable={onDragStart ? true : undefined}
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
    >
      <ChannelIcon channel={e.channel} className="cal-icon" />
      <span className="cal-chip-time">{timeOf(e)}</span>
      <span className="cal-chip-topic">
        {e.topic}
        {full ? <span className="font-normal opacity-75"> · {placement(e)}</span> : null}
      </span>
      {e.data_realm !== "live" ? (
        <span className="cal-chip-tag" data-tone="warning">
          {e.data_realm === "demo" ? "Demo" : "Test"}
        </span>
      ) : null}
      {mark ? (
        <span className="cal-chip-tag" data-tone={mark.tone} data-testid="post-mark">
          {full ? mark.label : mark.label.replace(/^Post /, "").replace(/^./, (c) => c.toUpperCase())}
        </span>
      ) : full ? (
        <span className="cal-chip-tag" data-tone={status.tone}>
          {status.label}
        </span>
      ) : null}
    </Link>
  );
}

/**
 * The month as a grid of days, each entry a chip with its channel's logo and brand colour. Dragging a chip to
 * another day moves the entry there at the same time (the change is kept in its history, like
 * an edit on its page, which is also the way to move one without a mouse). On a phone the days
 * show the logos and the chosen day's entries are listed below the grid.
 */
export function MonthView({
  anchor,
  today,
  entries,
  base,
  marks = {},
  reschedule,
}: {
  anchor: string;
  today: string;
  entries: Entry[];
  /** The calendar's address; an entry's page is `${base}/${id}`. */
  base: string;
  marks?: Marks;
  reschedule: Reschedule;
}) {
  const month = anchor.slice(0, 7);
  const [shown, move] = useOptimistic(entries, (list: Entry[], to: { id: string; planned_local: string }) =>
    list.map((e) => (e.id === to.id ? { ...e, planned_local: to.planned_local } : e)).sort(byTime),
  );
  const [pending, startTransition] = useTransition();
  const [result, setResult] = useState<FormState>({});
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);

  const channels = channelsOf(shown);
  const map = byDay(shown.filter((e) => !hidden.has(e.channel)));
  const firstBusy = [...map.keys()].filter((d) => d.slice(0, 7) === month).sort()[0];
  const [picked, setPicked] = useState<string | null>(null);
  const selected = picked ?? (today.slice(0, 7) === month ? today : (firstBusy ?? `${month}-01`));
  const selectedList = map.get(selected) ?? [];

  const drop = (day: string, id: string) => {
    const e = shown.find((x) => x.id === id);
    if (!e || e.planned_local.slice(0, 10) === day) return;
    const plannedLocal = onDay(e, day);
    startTransition(async () => {
      move({ id, planned_local: plannedLocal });
      setResult(await reschedule(id, e.version, plannedLocal));
    });
  };

  // "Plan an entry" is on the same page: the day goes into its form.
  const planOn = (day: string) => {
    const field = document.getElementById("new-date") as HTMLInputElement | null;
    if (!field) return;
    field.value = day;
    const topic = document.getElementById("new-topic");
    (topic ?? field).scrollIntoView({ block: "center", behavior: "smooth" });
    topic?.focus({ preventScroll: true });
  };

  return (
    <div className="flex flex-col gap-3">
      {channels.length > 1 ? (
        <div role="group" aria-label="Channels shown" className="flex flex-wrap gap-1.5">
          {channels.map((c) => (
            <button
              key={c}
              type="button"
              className="cal-key"
              data-channel={channelColour(c)}
              aria-pressed={!hidden.has(c)}
              onClick={() =>
                setHidden((now) => {
                  const next = new Set(now);
                  if (!next.delete(c)) next.add(c);
                  return next;
                })
              }
            >
              <ChannelIcon channel={c} className="cal-icon" />
              {channelLabel(c)}
            </button>
          ))}
        </div>
      ) : null}

      <div className="overflow-hidden rounded-[22px] border border-border bg-surface shadow-xs">
        <table className="w-full table-fixed border-collapse text-left">
          <caption className="sr-only">Entries by day</caption>
          <thead>
            <tr>
              {WEEKDAYS.map((d) => (
                <th
                  key={d}
                  scope="col"
                  className="border-b border-border px-1 py-2 text-center text-[11px] font-semibold tracking-wide text-fg-muted uppercase sm:px-2 sm:text-right"
                >
                  {d}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {monthGrid(anchor).map((week, row) => (
              <tr key={week[0]}>
                {week.map((day, col) => {
                  const list = map.get(day) ?? [];
                  const inMonth = day.slice(0, 7) === month;
                  const isToday = day === today;
                  const open = expanded === day;
                  const visible = open ? list.length : shownInCell(list.length);
                  return (
                    <td
                      key={day}
                      aria-label={`${dayLabel(day)}${list.length ? `, ${count(list.length)}` : ""}`}
                      aria-selected={day === selected}
                      data-drop={over === day && dragged !== null}
                      onDragOver={(event) => {
                        if (!event.dataTransfer.types.includes(DRAG_TYPE)) return;
                        event.preventDefault();
                        event.dataTransfer.dropEffect = "move";
                        if (over !== day) setOver(day);
                      }}
                      onDragLeave={(event) => {
                        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver((now) => (now === day ? null : now));
                      }}
                      onDrop={(event) => {
                        event.preventDefault();
                        const id = event.dataTransfer.getData(DRAG_TYPE);
                        setOver(null);
                        setDragged(null);
                        if (id) drop(day, id);
                      }}
                      className={`cal-cell relative h-14 border-border p-0.5 align-top transition-colors sm:h-28 sm:p-1.5 ${row > 0 ? "border-t" : ""} ${col > 0 ? "border-l" : ""} ${inMonth ? (col > 4 ? "bg-surface-muted/50" : "") : "bg-surface-muted"} ${day === selected ? "max-sm:bg-accent-soft" : ""}`}
                    >
                      {/* Phone: the whole day is one button that lists its entries below. */}
                      <button
                        type="button"
                        onClick={() => setPicked(day)}
                        aria-label={`Show ${dayLabel(day)}${list.length ? `, ${count(list.length)}` : ""}`}
                        aria-pressed={day === selected}
                        className="absolute inset-0 rounded-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus sm:hidden"
                      />
                      <div className="mb-1 flex items-center justify-center gap-1 sm:justify-end">
                        <button
                          type="button"
                          onClick={() => planOn(day)}
                          aria-label={`Plan an entry on ${dayLabel(day)}`}
                          title="Plan an entry on this day"
                          className="cal-add mr-auto hidden size-6 items-center justify-center rounded-full text-fg-muted transition-opacity hover:bg-accent-soft hover:text-accent focus-visible:outline-2 focus-visible:outline-focus sm:inline-flex"
                        >
                          <Plus aria-hidden="true" className="size-3.5" />
                        </button>
                        <span
                          className={`inline-flex size-6 items-center justify-center rounded-full text-[12px] tabular-nums ${isToday ? "bg-accent font-semibold text-accent-fg" : inMonth ? "text-fg" : "text-fg-muted"}`}
                        >
                          {Number(day.slice(8))}
                          {isToday ? <span className="sr-only"> (today)</span> : null}
                        </span>
                      </div>
                      {list.length > 0 ? (
                        <div aria-hidden="true" className="flex items-center justify-center gap-[3px] sm:hidden">
                          {list.slice(0, shownInCell(list.length)).map((e) => (
                            <span key={e.id} className="cal-dot" data-channel={channelColour(e.channel)} data-status={e.status}>
                              <ChannelIcon channel={e.channel} className="size-full" />
                            </span>
                          ))}
                          {list.length > 3 ? (
                            <span className="text-[10px] leading-[13px] font-medium text-fg-muted">+{list.length - shownInCell(list.length)}</span>
                          ) : null}
                        </div>
                      ) : null}
                      <ul className="hidden flex-col gap-0.5 sm:flex">
                        {list.slice(0, visible).map((e) => (
                          <li key={e.id} className="min-w-0">
                            <Chip
                              e={e}
                              href={`${base}/${e.id}`}
                              mark={marks[e.id]}
                              dragging={dragged === e.id}
                              onDragStart={
                                e.status === "cancelled"
                                  ? undefined
                                  : (event) => {
                                      event.dataTransfer.setData(DRAG_TYPE, e.id);
                                      event.dataTransfer.effectAllowed = "move";
                                      setDragged(e.id);
                                      setResult({});
                                    }
                              }
                              onDragEnd={() => {
                                setDragged(null);
                                setOver(null);
                              }}
                            />
                          </li>
                        ))}
                        {list.length > visible || open ? (
                          <li>
                            <button
                              type="button"
                              onClick={() => setExpanded(open ? null : day)}
                              aria-expanded={open}
                              className="rounded px-1.5 text-[11px] font-medium text-fg-muted hover:text-accent focus-visible:outline-2 focus-visible:outline-focus"
                            >
                              {open ? "Show fewer" : `${list.length - visible} more`}
                            </button>
                          </li>
                        ) : null}
                      </ul>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p role="status" className={`min-h-5 text-[13px] ${result.error ? "text-danger" : "text-fg-muted"}`}>
        {pending
          ? "Moving…"
          : result.error
            ? `Not moved: ${[result.error, ...(result.details ?? [])].join(" ")}`
            : (result.ok ?? <span className="hidden sm:inline">Drag an entry to another day to move it. It keeps its time.</span>)}
      </p>

      <section aria-label={`Entries on ${dayLabel(selected)}`} className="flex flex-col gap-2 sm:hidden">
        <h3 className="text-sm font-semibold">
          {dayHeading(selected)}
          {selected === today ? <span className="font-normal text-fg-muted"> · Today</span> : null}
        </h3>
        {selectedList.length === 0 ? <p className="text-[13px] text-fg-muted">Nothing planned</p> : null}
        <ul className="flex flex-col gap-1.5">
          {selectedList.map((e) => (
            <li key={e.id} className="min-w-0 [&_.cal-chip]:px-2.5 [&_.cal-chip]:py-2 [&_.cal-chip]:text-[13px]">
              <Chip e={e} href={`${base}/${e.id}`} mark={marks[e.id]} full />
            </li>
          ))}
        </ul>
        <button
          type="button"
          onClick={() => planOn(selected)}
          className="inline-flex items-center gap-1 self-start rounded-full px-1 py-1 text-[13px] font-medium text-accent"
        >
          <Plus aria-hidden="true" className="size-4" /> Plan an entry on this day
        </button>
      </section>
    </div>
  );
}
