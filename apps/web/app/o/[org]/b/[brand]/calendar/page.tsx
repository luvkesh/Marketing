import { Card, Field, Input, PageHeader, Select } from "@mos/ui";
import { ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { nextMonth, planName, WAITING } from "@/lib/monthly-plans";
import { dayLabel } from "@/lib/periods";
import { postMarks } from "@/lib/publishing";
import { notShown } from "@/lib/calendar-gaps";
import { can, rightsIn } from "@/lib/roles";
import { pageMarks } from "@/lib/content-pages";
import { nowIn } from "@/lib/calendar-past";
import { weekInfo } from "@/lib/calendar-week";
import { orgCountry } from "@/lib/preferences-server";
import {
  addDays,
  anchorDay,
  CALENDAR_VIEW_LABEL,
  CALENDAR_VIEWS,
  type CalendarView,
  calendarView,
  period,
  proposalAgent,
  todayIn,
} from "@/lib/calendar";

import { planEntry, rescheduleEntry } from "./actions";
import { loadChoices } from "./choices";
import { EntryFields } from "./entry-fields";
import { ContentGaps } from "./gaps";
import { MonthView } from "./month-view";
import { Board, ListView, Timeline } from "./views";
import { WeekView } from "./week-view";

// The period arrows: one rounded bar of pills, as in iCloud Calendar. The view switcher is the
// library's pill switcher (mos-segmented cal-views), kept to one row on a phone.
const PILL_BAR = "inline-flex max-w-full items-center gap-0.5 rounded-full border border-border bg-surface-muted p-0.5";
// The pill without its padding: the word pills add px-3, the arrows are a square of their own
// (two padding classes on one element fight, and the arrow was squeezed to a sliver).
const PILL_BASE =
  "inline-flex h-8 shrink-0 items-center justify-center rounded-full text-fg-muted transition-colors hover:text-fg focus-visible:outline-2 focus-visible:outline-focus";
const PILL = `${PILL_BASE} px-3`;
const ARROW = `${PILL_BASE} w-8`;

const UNIT_WORD = { month: "month", week: "week", quarter: "quarter" } as const;

export default async function Calendar({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const view = calendarView(query.view);
  const base = `/o/${org}/b/${brand}`;
  const here = (v: CalendarView, date?: string) => {
    const search = new URLSearchParams();
    if (v !== "month") search.set("view", v);
    if (date) search.set("date", date);
    const s = search.toString();
    return `${base}/calendar${s ? `?${s}` : ""}`;
  };
  const returnTo = here(view, query.date);
  const path = { org_id: org, brand_id: brand };
  const client = await api(returnTo);
  const [brandRow, country] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then((r) => data(r, returnTo)),
    orgCountry(client, org),
  ]);
  // Weeks start on the business's country's first day: Sunday in the US, Monday in India.
  const week = weekInfo(country);
  const today = todayIn(brandRow.timezone);
  const now = nowIn(brandRow.timezone);
  const anchor = anchorDay(query.date, today);
  const p = period(view, anchor, week.firstDay);
  const [entries, dayCounts, waiting, plans, campaigns, { choices, names }, posts, pages, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
        params: { path, query: { from: p.start, to: p.end } },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-days", {
        params: { path, query: { from: p.start, to: p.end } },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-proposals", {
        params: { path, query: { status: ["pending"] } },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/monthly-plans", {
        params: { path, query: { status: [...WAITING] } },
      })
      .then((r) => data(r, returnTo)),
    view === "timeline"
      ? client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", { params: { path } }).then((r) => data(r, returnTo))
      : Promise.resolve([]),
    loadChoices(client, org, brand, returnTo),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
        params: { path, query: { calendar_from: p.start, calendar_to: p.end } },
      })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/content-pages", {
        params: { path, query: { calendar_from: p.start, calendar_to: p.end } },
      })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
  ]);
  // People who only read see the calendar without the Plan buttons, dragging or the form.
  const canPlan = can(rightsIn(me, org), "planning.write");
  const href = (id: string) => `${base}/calendar/${id}`;
  // An empty period says so and points at the next entry, so a calendar whose entries are
  // all next month does not look like an empty calendar.
  // The month view's grid also shows the first and last days of the months around it; the
  // month is empty when none of its own days has an entry.
  const inPeriod = view === "month" ? entries.filter((e) => e.planned_local.slice(0, 7) === anchor.slice(0, 7)) : entries;
  const after = view === "month" ? nextMonth(anchor) : addDays(p.end, 1);
  const upcoming =
    inPeriod.length === 0 && view !== "timeline"
      ? await client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
            params: { path, query: { from: after, to: addDays(after, 179) } },
          })
          .then((r) => data(r, returnTo).find((e) => e.status !== "cancelled") ?? null)
      : null;
  // The posts of each entry (backlog 5.4.7): the most urgent one shows on the entry.
  // Website entries show their page instead (backlog 6.4.2): verified once it is live.
  // Only posts on the entry's own channel mark it: an X version made from a LinkedIn entry's
  // content does not say how the LinkedIn post went.
  const marks = new Map([...pageMarks(pages), ...postMarks(posts, new Map(entries.map((e) => [e.id, e.channel])))]);
  const unit = UNIT_WORD[p.unit];
  // The list stops at a cap (bug t5-8): say how many are left out, and mark those days, so a
  // full day is never shown as one with nothing planned.
  const missing = notShown(entries, dayCounts);
  const lastShown = entries.at(-1)?.planned_local.slice(0, 10);

  return (
    <>
      <PageHeader
        title="Calendar"
        description="What goes out, where and when, in your brand's time zone. Every entry serves a goal, and every change is kept."
      />
      {/* One column at every width: the page is at most 7xl wide, so a side column on wide
          screens only made the calendar narrower than on a laptop. */}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6">
        <div className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
            <h2 className="text-2xl font-semibold tracking-tight">{p.label}</h2>
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <nav aria-label="Period" className={`${PILL_BAR} text-sm`}>
                <Link href={here(view, p.previous)} aria-label={`Previous ${unit}`} title={`Previous ${unit}`} className={ARROW}>
                  <ChevronLeft aria-hidden="true" className="size-5 shrink-0 text-fg" />
                </Link>
                <Link href={here(view)} className={PILL}>
                  Today
                </Link>
                <Link href={here(view, p.next)} aria-label={`Next ${unit}`} title={`Next ${unit}`} className={ARROW}>
                  <ChevronRight aria-hidden="true" className="size-5 shrink-0 text-fg" />
                </Link>
              </nav>
              <nav aria-label="Calendar view" className="mos-segmented cal-views">
                {CALENDAR_VIEWS.map((v) => (
                  <Link key={v} href={here(v, query.date)} aria-current={v === view ? "page" : undefined}>
                    {CALENDAR_VIEW_LABEL[v]}
                  </Link>
                ))}
              </nav>
            </div>
          </div>
          {inPeriod.length === 0 && view !== "timeline" && view !== "list" ? (
            <p className="text-sm text-fg-muted" data-testid="empty-period">
              Nothing is planned for this {unit}.{" "}
              {upcoming ? (
                <>
                  Next up:{" "}
                  <Link href={here(view, upcoming.planned_local.slice(0, 10))} className="text-accent hover:underline">
                    {upcoming.topic} on {dayLabel(upcoming.planned_local.slice(0, 10))}
                  </Link>
                  .
                </>
              ) : (
                canPlan ? "Plan an entry with the form, or ask the AI planner for a monthly plan." : "Nothing is planned for this period yet."
              )}
            </p>
          ) : null}
          {missing ? (
            <p role="status" className="text-sm text-fg-muted" data-testid="not-all-shown">
              This {unit} has {missing.total.toLocaleString("en-GB")} entries, more than can be shown at once: you see the first{" "}
              {missing.shown.toLocaleString("en-GB")}
              {lastShown ? `, up to ${dayLabel(lastShown)}` : ""}. Days marked &ldquo;not shown&rdquo; have more.{" "}
              {view !== "week" && lastShown ? (
                <Link href={here("week", lastShown)} className="text-accent hover:underline">
                  Open that week
                </Link>
              ) : null}
            </p>
          ) : null}
          {view === "month" ? (
            <MonthView
              // A new month is a fresh grid: the day picked on the phone in the last one
              // does not carry over to a month where it is not shown.
              key={anchor}
              anchor={anchor}
              week={week}
              today={today}
              now={now}
              entries={entries}
              notShown={missing?.perDay}
              base={`${base}/calendar`}
              marks={Object.fromEntries(marks)}
              reschedule={canPlan ? rescheduleEntry.bind(null, org, brand) : null}
            />
          ) : null}
          {view === "week" ? (
            <WeekView
              key={anchor}
              start={p.start}
              end={p.end}
              week={week}
              today={today}
              now={now}
              entries={entries}
              notShown={missing?.perDay}
              base={`${base}/calendar`}
              marks={Object.fromEntries(marks)}
              reschedule={canPlan ? rescheduleEntry.bind(null, org, brand) : null}
            />
          ) : null}
          {view === "list" ? <ListView entries={entries} names={names} href={href} marks={marks} now={now} /> : null}
          {view === "kanban" ? <Board entries={entries} org={org} brand={brand} href={href} canPlan={canPlan} now={now} marks={marks} /> : null}
          {view === "timeline" ? (
            <Timeline start={p.start} end={p.end} campaigns={campaigns} entries={entries} campaignsHref={`${base}/campaigns`} />
          ) : null}
        </div>

        <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-2">
          {waiting.length > 0 ? (
            <Card role="region" aria-labelledby="waiting-proposals">
              <h2 id="waiting-proposals" className="mb-2 font-medium">
                Changes the AI suggests
              </h2>
              <p className="mb-3 text-[0.8125rem] text-fg-muted">
                {waiting.length === 1 ? "One change waits" : `${waiting.length} changes wait`} for you to accept or reject.
              </p>
              <ul className="flex flex-col gap-1.5 text-sm">
                {waiting.map((w) => (
                  <li key={w.id}>
                    <Link href={href(w.entry_id)} className="text-accent hover:underline">
                      {w.entry_topic}
                    </Link>
                    <span className="text-fg-muted"> · {proposalAgent(w.agent_ref)}</span>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          <ContentGaps org={org} brand={brand} today={today} returnTo={returnTo} />
          <Card role="region" aria-labelledby="monthly-plans">
            <h2 id="monthly-plans" className="mb-2 font-medium">
              Monthly plans
            </h2>
            <p className="mb-2 text-[0.8125rem] text-fg-muted">
              {plans.length === 0
                ? "The AI planner drafts a month of entries for you to approve."
                : `${plans.length === 1 ? "One plan waits" : `${plans.length} plans wait`} for you to approve or reject.`}
            </p>
            <ul className="mb-2 flex flex-col gap-1.5 text-sm">
              {plans.map((pl) => (
                <li key={pl.id}>
                  <Link href={`${base}/calendar/plans/${pl.id}`} className="text-accent hover:underline">
                    {planName(pl, plans)}
                  </Link>
                </li>
              ))}
            </ul>
            <Link href={`${base}/calendar/plans`} className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-sm text-accent hover:underline">
              All monthly plans
            </Link>
          </Card>
          {canPlan ? (
          <Card role="region" aria-labelledby="plan-entry">
            <h2 id="plan-entry" className="mb-4 font-medium">
              Plan an entry
            </h2>
            <ActionForm action={planEntry.bind(null, org, brand)} submitLabel="Add to calendar" resetOnSuccess>
              <EntryFields idPrefix="new" choices={choices} />
              <Field id="new-status" label="Status">
                <Select id="new-status" name="status" defaultValue="planned">
                  <option value="planned">Planned</option>
                  <option value="idea">Idea</option>
                </Select>
              </Field>
              <Field id="new-note" label="Note (optional)" hint="Kept in the entry's history.">
                <Input id="new-note" name="note" maxLength={1000} />
              </Field>
            </ActionForm>
          </Card>
          ) : null}
        </div>
      </div>
    </>
  );
}
