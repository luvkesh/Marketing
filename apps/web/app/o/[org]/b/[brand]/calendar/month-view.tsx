"use client";

import { Plus, RotateCcw } from "lucide-react";
import { useState } from "react";

import { ChannelTile } from "@/components/channel-logo";
import {
  byDay,
  channelColour,
  channelLabel,
  channelsOf,
  COLUMNS,
  dayHeading,
  type Entry,
  type EntryStatus,
  ENTRY_STATUS,
  monthGrid,
  shownInCell,
} from "@/lib/calendar";
import { STATUS_ICON } from "@/lib/calendar-icons";
import { MONDAY_WEEK, type WeekInfo, weekOrder } from "@/lib/calendar-week";
import { dayLabel } from "@/lib/periods";

import { Chip, type Marks, MoveTo, planOn, type Reschedule, useMoves } from "./chip";

/** Short weekday names by getUTCDay number (0 is Sunday). */
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
/** A day's weekday number (0 is Sunday), from its ISO date. */
export const weekdayOf = (day: string) => new Date(`${day}T00:00:00Z`).getUTCDay();

const count = (n: number) => `${n} ${n === 1 ? "entry" : "entries"}`;
const toggle = <T,>(set: ReadonlySet<T>, item: T) => {
  const next = new Set(set);
  if (!next.delete(item)) next.add(item);
  return next;
};

/**
 * The filters above a month or week: one button per status and per channel, each with its
 * picture and how many entries it has, that hides or shows those entries.
 */
export function Filters({
  entries,
  hiddenStatus,
  hiddenChannel,
  onStatus,
  onChannel,
  onReset,
}: {
  entries: readonly Entry[];
  hiddenStatus: ReadonlySet<EntryStatus>;
  hiddenChannel: ReadonlySet<string>;
  onStatus: (s: EntryStatus) => void;
  onChannel: (c: string) => void;
  onReset: () => void;
}) {
  if (entries.length === 0) return null;
  const channels = channelsOf(entries);
  const statuses = COLUMNS.filter((s) => entries.some((e) => e.status === s));
  const tally = (pick: (e: Entry) => boolean) => entries.filter(pick).length;
  const filtered = hiddenStatus.size > 0 || hiddenChannel.size > 0;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <div role="group" aria-label="Statuses shown" className="flex flex-wrap gap-1.5">
          {statuses.map((s) => {
            const Icon = STATUS_ICON[s];
            return (
              <button key={s} type="button" className="cal-key" data-status={s} aria-pressed={!hiddenStatus.has(s)} onClick={() => onStatus(s)}>
                <span className="cal-key-icon" data-status={s}>
                  <Icon aria-hidden="true" />
                </span>
                {ENTRY_STATUS[s].label}
                <span className="cal-key-count">{tally((e) => e.status === s)}</span>
              </button>
            );
          })}
        </div>
        {filtered ? (
          <button type="button" onClick={onReset} className="cal-key cal-key-reset">
            <RotateCcw aria-hidden="true" className="size-3.5" />
            Show everything
          </button>
        ) : null}
      </div>
      {channels.length > 1 ? (
        <div role="group" aria-label="Channels shown" className="flex flex-wrap gap-1.5">
          {channels.map((c) => (
            <button
              key={c}
              type="button"
              className="cal-key"
              data-channel={channelColour(c)}
              aria-pressed={!hiddenChannel.has(c)}
              onClick={() => onChannel(c)}
            >
              <ChannelTile channel={c} size={18} className="cal-tile" />
              {channelLabel(c)}
              <span className="cal-key-count">{tally((e) => e.channel === c)}</span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** The status and channel filters' state, shared by the month and week views. */
export function useFilters() {
  const [hiddenStatus, setHiddenStatus] = useState<ReadonlySet<EntryStatus>>(new Set());
  const [hiddenChannel, setHiddenChannel] = useState<ReadonlySet<string>>(new Set());
  return {
    hiddenStatus,
    hiddenChannel,
    onStatus: (s: EntryStatus) => setHiddenStatus((now) => toggle(now, s)),
    onChannel: (c: string) => setHiddenChannel((now) => toggle(now, c)),
    onReset: () => {
      setHiddenStatus(new Set());
      setHiddenChannel(new Set());
    },
    keep: (e: Entry) => !hiddenStatus.has(e.status) && !hiddenChannel.has(e.channel),
  };
}

/**
 * The month as a grid of days, each entry a chip with its channel's app-style tile. Dragging a
 * chip to another day moves the entry there at the same time (the change is kept in its
 * history, like an edit on its page, which is also the way to move one without a mouse). On a
 * phone, and on a touch phone turned sideways, the days show the tiles and the chosen day's
 * entries are listed below the grid, each with a Move button (dragging needs a mouse).
 */
export function MonthView({
  anchor,
  today,
  now,
  entries,
  notShown = {},
  base,
  marks = {},
  reschedule,
  week = MONDAY_WEEK,
}: {
  /** The business's week: the day it starts on and its weekend (lib/calendar-week.ts). */
  week?: WeekInfo;
  anchor: string;
  today: string;
  /** The brand's wall clock now: planned entries before it show as missed. */
  now?: string;
  entries: Entry[];
  /** Per day, entries left out because the list stops at a cap: never shown as empty. */
  notShown?: Record<string, number>;
  /** The calendar's address; an entry's page is `${base}/${id}`. */
  base: string;
  marks?: Marks;
  /** Null for people who only read: no dragging and no Plan buttons. */
  reschedule: Reschedule | null;
}) {
  const month = anchor.slice(0, 7);
  const { shown, dragProps, dropProps, line, moveTo } = useMoves(entries, reschedule);
  const filters = useFilters();
  const [expanded, setExpanded] = useState<string | null>(null);

  const map = byDay(shown.filter(filters.keep));
  const firstBusy = [...map.keys()].filter((d) => d.slice(0, 7) === month).sort()[0];
  const [picked, setPicked] = useState<string | null>(null);
  const selected = picked ?? (today.slice(0, 7) === month ? today : (firstBusy ?? `${month}-01`));
  const selectedList = map.get(selected) ?? [];

  return (
    <div className="flex flex-col gap-3">
      {/* The counts are the month's own: the grid's days of the months around it are left out,
          as in the List and Board for the same month. */}
      <Filters entries={shown.filter((e) => e.planned_local.slice(0, 7) === month)} {...filters} />

      <div className="cal-month mos-liquid">
        <table className="w-full table-fixed border-collapse text-left">
          <caption className="sr-only">Entries by day</caption>
          <thead>
            <tr>
              {weekOrder(week.firstDay).map((n) => (
                <th key={n} scope="col" className="cal-weekday" data-weekend={week.weekend.includes(n)}>
                  {WEEKDAYS[n]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {monthGrid(anchor, week.firstDay).map((days, row) => (
              <tr key={days[0]}>
                {days.map((day, col) => {
                  const list = map.get(day) ?? [];
                  const inMonth = day.slice(0, 7) === month;
                  const isToday = day === today;
                  const open = expanded === day;
                  const visible = open ? list.length : shownInCell(list.length);
                  return (
                    <td
                      key={day}
                      aria-label={`${dayLabel(day)}${list.length ? `, ${count(list.length)}` : ""}`}
                      aria-current={isToday ? "date" : undefined}
                      {...dropProps(day)}
                      data-outside={!inMonth}
                      data-weekend={week.weekend.includes(weekdayOf(day))}
                      data-past={day < today}
                      data-picked={day === selected}
                      className={`cal-cell cal-cell-month relative align-top ${row > 0 ? "border-t" : ""} ${col > 0 ? "border-l" : ""}`}
                    >
                      {/* Phone: the whole day is one button that lists its entries below. */}
                      <button
                        type="button"
                        onClick={() => setPicked(day)}
                        aria-label={`Show ${dayLabel(day)}${list.length ? `, ${count(list.length)}` : ""}`}
                        aria-pressed={day === selected}
                        className="cal-cell-pick absolute inset-0 rounded-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus"
                      />
                      <div className="cal-cell-head mb-1 flex items-center gap-1">
                        {reschedule ? (
                          <button
                            type="button"
                            onClick={() => planOn(day)}
                            aria-label={`Plan an entry on ${dayLabel(day)}`}
                            title="Plan an entry on this day"
                            className="cal-add mr-auto"
                          >
                            <Plus aria-hidden="true" className="size-3.5" />
                          </button>
                        ) : null}
                        <span className="cal-daynum">
                          {Number(day.slice(8))}
                          {isToday ? <span className="sr-only"> (today)</span> : null}
                        </span>
                      </div>
                      {list.length > 0 ? (
                        <div aria-hidden="true" className="cal-cell-dots flex-wrap items-center justify-center gap-[3px]">
                          {list.slice(0, shownInCell(list.length)).map((e) => (
                            <span key={e.id} className="cal-dot" data-status={e.status}>
                              <ChannelTile channel={e.channel} size={14} />
                            </span>
                          ))}
                          {list.length > 3 ? (
                            <span className="cal-cell-more">+{list.length - shownInCell(list.length)}</span>
                          ) : null}
                        </div>
                      ) : null}
                      <ul className="cal-cell-chips flex-col gap-[3px]">
                        {list.slice(0, visible).map((e) => (
                          <li key={e.id} className="min-w-0">
                            <Chip e={e} href={`${base}/${e.id}`} mark={marks[e.id]} now={now} {...dragProps(e)} />
                          </li>
                        ))}
                        {notShown[day] ? (
                          <li className="cal-more" data-testid="day-not-shown">
                            {notShown[day]} not shown
                          </li>
                        ) : null}
                        {list.length > visible || open ? (
                          <li>
                            <button type="button" onClick={() => setExpanded(open ? null : day)} aria-expanded={open} className="cal-more">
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

      {line}

      <section aria-label={`Entries on ${dayLabel(selected)}`} className="cal-day-list flex-col gap-2">
        <h3 className="text-sm font-semibold">
          {dayHeading(selected)}
          {selected === today ? <span className="font-normal text-fg-muted"> · Today</span> : null}
        </h3>
        {notShown[selected] ? (
          <p className="text-[0.8125rem] text-fg-muted">{notShown[selected]} more not shown here</p>
        ) : selectedList.length === 0 ? (
          <p className="text-[0.8125rem] text-fg-muted">Nothing planned</p>
        ) : null}
        <ul className="flex flex-col gap-1.5">
          {selectedList.map((e) => (
            <li key={e.id} className="flex min-w-0 flex-col">
              <Chip e={e} href={`${base}/${e.id}`} mark={marks[e.id]} layout="row" now={now} />
              {reschedule ? <MoveTo e={e} onMove={moveTo} /> : null}
            </li>
          ))}
        </ul>
        {reschedule ? (
          <button
            type="button"
            onClick={() => planOn(selected)}
            className="inline-flex min-h-11 items-center gap-1 self-start rounded-full px-1 py-1 text-[0.8125rem] font-medium text-accent"
          >
            <Plus aria-hidden="true" className="size-4" /> Plan an entry on this day
          </button>
        ) : null}
      </section>
    </div>
  );
}
