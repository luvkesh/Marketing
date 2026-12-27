"use client";

import { Plus } from "lucide-react";

import { byDay, dayHeading, days, type Entry } from "@/lib/calendar";
import { MONDAY_WEEK, type WeekInfo } from "@/lib/calendar-week";
import { dayLabel } from "@/lib/periods";

import { Chip, type Marks, MoveTo, planOn, type Reschedule, useMoves } from "./chip";
import { Filters, useFilters, weekdayOf } from "./month-view";

const WEEKDAY = (day: string) => new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });

/**
 * The week as seven columns of cards, one card per entry with its channel's tile, time, status
 * and topic. Cards drag to another day as in the month (on a touch screen, a Move button under
 * each card does it with taps); each day has its own "Plan" button.
 */
export function WeekView({
  start,
  end,
  today,
  now,
  entries,
  notShown = {},
  base,
  marks = {},
  reschedule,
  week = MONDAY_WEEK,
}: {
  /** The business's week: its weekend is marked (the start is in `start`). */
  week?: WeekInfo;
  start: string;
  end: string;
  today: string;
  /** The brand's wall clock now: planned entries before it show as missed. */
  now?: string;
  entries: Entry[];
  /** Per day, entries left out because the list stops at a cap: never shown as empty. */
  notShown?: Record<string, number>;
  base: string;
  marks?: Marks;
  /** Null for people who only read: no dragging and no Plan buttons. */
  reschedule: Reschedule | null;
}) {
  const { shown, dragProps, dropProps, line, moveTo } = useMoves(entries, reschedule);
  const filters = useFilters();
  const map = byDay(shown.filter(filters.keep));
  return (
    <div className="flex flex-col gap-3">
      <Filters entries={shown} {...filters} />
      <div className="cal-month cal-week mos-liquid">
        {days(start, end).map((day) => {
          const list = map.get(day) ?? [];
          const isToday = day === today;
          return (
            <section
              key={day}
              aria-label={dayLabel(day)}
              aria-current={isToday ? "date" : undefined}
              {...dropProps(day)}
              data-weekend={week.weekend.includes(weekdayOf(day))}
              data-past={day < today}
              className="cal-cell cal-week-day"
            >
              <h3 className="cal-week-head">
                <span aria-hidden="true" className="cal-weekday">
                  {WEEKDAY(day)}
                </span>
                <span aria-hidden="true" className="cal-daynum">
                  {Number(day.slice(8))}
                </span>
                <span className="sr-only">
                  {dayHeading(day)}
                  {isToday ? " (today)" : ""}
                </span>
              </h3>
              {notShown[day] ? (
                <p className="cal-empty" data-testid="day-not-shown">
                  {notShown[day]} not shown
                </p>
              ) : list.length === 0 ? (
                <p className="cal-empty">Nothing planned</p>
              ) : null}
              <ul className="flex flex-col gap-1.5">
                {list.map((e) => (
                  <li key={e.id} className="flex min-w-0 flex-col">
                    <Chip e={e} href={`${base}/${e.id}`} mark={marks[e.id]} layout="card" now={now} {...dragProps(e)} />
                    {reschedule ? <MoveTo e={e} onMove={moveTo} className="cal-move-touch" /> : null}
                  </li>
                ))}
              </ul>
              {reschedule ? (
                <button type="button" onClick={() => planOn(day)} aria-label={`Plan an entry on ${dayLabel(day)}`} className="cal-week-add">
                  <Plus aria-hidden="true" className="size-3.5" /> Plan
                </button>
              ) : null}
            </section>
          );
        })}
      </div>
      {line}
    </div>
  );
}
