import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { optional, text } from "./form";
import { agentName } from "./workforce";
import { zoneName } from "./when";

export type Entry = Schemas["CalendarEntryOut"];
export type EntryStatus = Entry["status"];
export type Revision = Schemas["CalendarRevisionOut"];
export type Proposal = Schemas["CalendarProposalOut"];

export const ENTRY_STATUS: Record<EntryStatus, { label: string; tone: Tone }> = {
  idea: { label: "Idea", tone: "neutral" },
  planned: { label: "Planned", tone: "info" },
  in_production: { label: "In production", tone: "warning" },
  ready: { label: "Ready", tone: "success" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

/** Kanban columns, in the order work moves. */
export const COLUMNS: readonly EntryStatus[] = ["idea", "planned", "in_production", "ready", "cancelled"];

/** Where an entry can go (mirrors mos.planning.calendar.TRANSITIONS); cancelling asks why. */
export const ENTRY_MOVES: Record<EntryStatus, { to: EntryStatus; label: string }[]> = {
  idea: [
    { to: "planned", label: "Plan it" },
    { to: "cancelled", label: "Cancel" },
  ],
  planned: [
    { to: "in_production", label: "Start production" },
    { to: "idea", label: "Back to idea" },
    { to: "cancelled", label: "Cancel" },
  ],
  in_production: [
    { to: "ready", label: "Mark ready" },
    { to: "planned", label: "Back to planned" },
    { to: "cancelled", label: "Cancel" },
  ],
  ready: [
    { to: "in_production", label: "Back to production" },
    { to: "cancelled", label: "Cancel" },
  ],
  cancelled: [{ to: "idea", label: "Restore as an idea" }],
};

/**
 * The moves a person is offered. "In production" and "Ready" follow the work in the Studio and
 * publishing by themselves (mos.planning.api), so a button that only flips the status to them
 * is not offered: an owner took "Start production" for making the post. Once work exists for
 * the entry (`hasWork`: a brief, or a status the work set) only cancelling is left; a manual
 * move back would contradict the brief or post. An entry flipped by hand before can go back.
 */
export function entryMoves(status: EntryStatus, hasWork: boolean): { to: EntryStatus; label: string }[] {
  if (hasWork && status !== "cancelled") return ENTRY_MOVES[status].filter((m) => m.to === "cancelled");
  return ENTRY_MOVES[status].filter((m) => m.to !== "in_production" && m.to !== "ready");
}

export const CALENDAR_VIEWS = ["month", "week", "list", "kanban", "timeline"] as const;
export type CalendarView = (typeof CALENDAR_VIEWS)[number];
export const CALENDAR_VIEW_LABEL: Record<CalendarView, string> = {
  month: "Month",
  week: "Week",
  list: "List",
  kanban: "Board",
  timeline: "Timeline",
};

export function calendarView(value: string | undefined): CalendarView {
  return CALENDAR_VIEWS.includes(value as CalendarView) ? (value as CalendarView) : "month";
}

const CHANNEL_LABEL: Record<string, string> = {
  instagram: "Instagram",
  facebook: "Facebook",
  youtube: "YouTube",
  whatsapp: "WhatsApp",
  linkedin: "LinkedIn",
  x: "X",
  email: "Email",
  website: "Website",
};
const FORMAT_LABEL: Record<string, string> = {
  campaign_email: "Campaign email",
  blog_post: "Blog post",
  landing_page: "Landing page",
};
const words = (key: string) => {
  const spaced = key.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
};
export const channelLabel = (key: string) => CHANNEL_LABEL[key] ?? words(key);
export const formatLabel = (key: string) => FORMAT_LABEL[key] ?? words(key);
export const placement = (e: { channel: string; format: string }) => {
  const format = formatLabel(e.format);
  // "Campaign email", not "Email campaign email".
  if (format.toLowerCase().split(" ").includes(channelLabel(e.channel).toLowerCase())) return format;
  return `${channelLabel(e.channel)} ${format.toLowerCase()}`;
};

/** Channels with a colour of their own on the calendar (packages/ui/src/css/calendar.css); the rest share one. */
const CHANNEL_COLOURS = new Set(Object.keys(CHANNEL_LABEL));
export const channelColour = (key: string) => (CHANNEL_COLOURS.has(key) ? key : "other");

/** The channels a set of entries uses, in name order, for the month view's colour key. */
export function channelsOf(entries: readonly { channel: string }[]): string[] {
  return [...new Set(entries.map((e) => e.channel))].sort((a, b) => channelLabel(a).localeCompare(channelLabel(b)));
}

/** How many of a day's entries a month cell shows: all that fit, or one fewer to leave room
 * for the "more" line. */
export function shownInCell(count: number, room = 3): number {
  return count <= room ? count : room - 1;
}

/** The same time on another day, as the API's local time: "2027-01-08T10:00:00". */
export const onDay = (e: { planned_local: string }, day: string) => `${day}${e.planned_local.slice(10)}`;

// Calendar arithmetic on ISO dates (YYYY-MM-DD), in UTC so no local zone shifts a day.
const parse = (iso: string) => new Date(`${iso}T00:00:00Z`);
const iso = (d: Date) => d.toISOString().slice(0, 10);
export function addDays(day: string, n: number): string {
  const d = parse(day);
  d.setUTCDate(d.getUTCDate() + n);
  return iso(d);
}
function addMonths(day: string, n: number): string {
  const d = parse(day);
  return iso(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1)));
}
/**
 * The first day of the week the day falls in: Monday unless `firstDay` says otherwise
 * (0 Sunday to 6 Saturday, as getUTCDay; see lib/calendar-week.ts).
 */
export function weekStart(day: string, firstDay = 1): string {
  const d = parse(day);
  return addDays(day, -((d.getUTCDay() - firstDay + 7) % 7));
}
const monthStart = (day: string) => `${day.slice(0, 7)}-01`;
const monthEnd = (day: string) => addDays(addMonths(day, 1), -1);
const monthName = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", month: "long", year: "numeric" });
const longMonth = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", month: "long" });
const dayMonth = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
const weekday = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });

/** "Mon, 4 Jan" */
export const dayHeading = (day: string) => weekday.format(parse(day));

/** Today's date in a time zone (the brand's), as YYYY-MM-DD. */
export function todayIn(timeZone: string, now: Date = new Date()): string {
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
  } catch {
    return iso(now);
  }
}

/** A valid ISO date from the query, or today. */
export function anchorDay(value: string | undefined, today: string): string {
  if (value && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(parse(value).getTime())) return iso(parse(value));
  return today;
}

export interface Period {
  /** The days fetched and shown (a month view shows whole weeks). */
  start: string;
  end: string;
  label: string;
  previous: string;
  next: string;
  unit: "month" | "week" | "quarter";
}

/** The period a view shows around a day; weeks start on `firstDay` (Monday by default). */
export function period(view: CalendarView, day: string, firstDay = 1): Period {
  if (view === "week") {
    const start = weekStart(day, firstDay);
    return {
      start,
      end: addDays(start, 6),
      label: `Week of ${dayMonth.format(parse(start))}`,
      previous: addDays(start, -7),
      next: addDays(start, 7),
      unit: "week",
    };
  }
  if (view === "timeline") {
    const d = parse(day);
    const start = iso(new Date(Date.UTC(d.getUTCFullYear(), Math.floor(d.getUTCMonth() / 3) * 3, 1)));
    const end = addDays(addMonths(start, 3), -1);
    return {
      start,
      end,
      label: `${longMonth.format(parse(start))} to ${monthName.format(parse(end))}`,
      previous: addMonths(start, -3),
      next: addMonths(start, 3),
      unit: "quarter",
    };
  }
  const first = monthStart(day);
  const last = monthEnd(day);
  const grid = view === "month";
  return {
    start: grid ? weekStart(first, firstDay) : first,
    end: grid ? addDays(weekStart(last, firstDay), 6) : last,
    label: monthName.format(parse(first)),
    previous: addMonths(first, -1),
    next: addMonths(first, 1),
    unit: "month",
  };
}

/** Whole weeks (starting on `firstDay`, Monday by default) covering the month the day is in. */
export function monthGrid(day: string, firstDay = 1): string[][] {
  const { start, end } = period("month", day, firstDay);
  const weeks: string[][] = [];
  for (let d = start; d <= end; d = addDays(d, 7)) weeks.push(Array.from({ length: 7 }, (_, i) => addDays(d, i)));
  return weeks;
}

export function days(start: string, end: string): string[] {
  const out: string[] = [];
  for (let d = start; d <= end; d = addDays(d, 1)) out.push(d);
  return out;
}

/** Entries by their local day, keeping time order. */
export function byDay(entries: Entry[]): Map<string, Entry[]> {
  const out = new Map<string, Entry[]>();
  for (const e of entries) {
    const day = e.planned_local.slice(0, 10);
    out.set(day, [...(out.get(day) ?? []), e]);
  }
  return out;
}

/** "10:00" */
export const timeOf = (e: { planned_local: string }) => e.planned_local.slice(11, 16);

/** "Tue, 5 Jan 2027, 10:00 (Kolkata time)" */
export function when(e: { planned_local: string; timezone: string }): string {
  const day = e.planned_local.slice(0, 10);
  return `${dayHeading(day)} ${day.slice(0, 4)}, ${timeOf(e)} (${zoneName(e.timezone)})`;
}

/** Where a campaign sits on a timeline, in percent of the range; null when outside it. */
export function bar(
  start: string,
  end: string | null,
  rangeStart: string,
  rangeEnd: string,
): { left: number; width: number } | null {
  const last = end ?? rangeEnd;
  if (last < rangeStart || start > rangeEnd) return null;
  const total = days(rangeStart, rangeEnd).length;
  const from = start < rangeStart ? rangeStart : start;
  const to = last > rangeEnd ? rangeEnd : last;
  const offset = days(rangeStart, from).length - 1;
  const span = days(from, to).length;
  return { left: (offset / total) * 100, width: (span / total) * 100 };
}

/** The form's fields as an entry: "channel/format" from one select, the local time from two. */
export function entryFields(form: FormData) {
  const [channel = "", format = ""] = text(form, "placement").split("/");
  const time = text(form, "time") || "09:00";
  return {
    topic: text(form, "topic"),
    brief: optional(form, "brief"),
    objective_id: text(form, "objective_id"),
    kpi_key: text(form, "kpi_key"),
    campaign_id: optional(form, "campaign_id"),
    pillar_key: optional(form, "pillar_key"),
    audience_segment_id: optional(form, "audience_segment_id"),
    opportunity_id: optional(form, "opportunity_id"),
    channel,
    format,
    planned_local: `${text(form, "date")}T${time.length === 5 ? `${time}:00` : time}`,
  };
}

const FIELD_LABEL: Record<string, string> = {
  topic: "topic",
  brief: "brief",
  objective_id: "goal",
  kpi_key: "number to track",
  campaign_id: "campaign",
  strategy_id: "strategy",
  pillar_key: "theme",
  audience_segment_id: "customer group",
  opportunity_id: "idea",
  channel: "channel",
  format: "format",
  planned_at: "time",
  timezone: "time zone",
  status: "status",
};

/** One line for a revision: "Planned", "Changed time and topic", "Moved from Planned to Ready". */
export function revisionSummary(r: Revision): string {
  if (r.change === "created") {
    const status = String(r.after.status ?? "planned") as EntryStatus;
    return status === "idea" ? "Added as an idea" : "Planned";
  }
  if (r.change === "status") {
    const from = ENTRY_STATUS[String(r.before?.status) as EntryStatus]?.label ?? "?";
    const to = ENTRY_STATUS[String(r.after.status) as EntryStatus]?.label ?? "?";
    return `Moved from ${from} to ${to}`;
  }
  const fields = [...new Set(r.changed_fields.filter((f) => f !== "strategy_id").map((f) => FIELD_LABEL[f] ?? f))];
  if (fields.length === 0) return "Changed";
  const listed = fields.length === 1 ? fields[0] : `${fields.slice(0, -1).join(", ")} and ${fields.at(-1)}`;
  return `Changed ${listed}`;
}

/** Who made a change: the person's name when `person` knows it (the team list), else "a person". */
export function actorLabel(r: Revision, person: (userId: string) => string | undefined = () => undefined): string {
  if (r.actor_type === "agent") return r.proposal_id ? "the AI, on its own" : "the AI";
  const who = (r.user_id ? person(r.user_id) : undefined) ?? "a person";
  return r.proposal_id ? `${who}, accepting the AI's suggestion` : who;
}

export const PROPOSAL_STATUS: Record<Proposal["status"], { label: string; tone: Tone }> = {
  pending: { label: "Waiting for a person", tone: "warning" },
  applied: { label: "Made by the AI", tone: "info" },
  accepted: { label: "Accepted", tone: "success" },
  rejected: { label: "Rejected", tone: "neutral" },
  refused: { label: "Refused", tone: "danger" },
};

/** "Content strategist (version 1)" from "d7.content_strategist@1". */
export function proposalAgent(ref: string): string {
  const [id, version] = ref.split("@", 2);
  return version ? `${agentName(id!)} (version ${version})` : agentName(ref);
}

const GATEWAY_NOTE: Record<string, string> = {
  advisory_only: "The AI only advises here (AI permissions level 1), so a person decides.",
  prepare_only: "At this AI permissions level a person decides.",
  approval_required: "At this AI permissions level a person decides.",
  not_routine:
    "The entry is within 48 hours, or the change would bring it there, so a person decides.",
  level_too_low: "At this AI permissions level a person decides.",
  not_delegated: "This AI team member may not change the calendar.",
  department_not_allowed: "This part of the AI team may not change the calendar.",
  paused: "Actions are paused here.",
  organization_suspended: "The organization is suspended.",
};

/** Why the Action Gateway decided as it did, in words. */
export function gatewayNote(p: Proposal): string {
  if (p.decision === "allow") {
    return `More than 48 hours ahead at AI permissions level ${p.autonomy_level ?? "?"}, so the AI could make it.`;
  }
  const last = p.reasons.at(-1);
  if (!last) return "";
  return GATEWAY_NOTE[last.code] ?? last.message;
}

/** The fields a proposal changes, in the order a person reads an entry. */
export function proposedFields(p: Proposal): [string, unknown][] {
  if (p.kind === "status") return [["status", p.target_status]];
  const changes = p.changes ?? {};
  const order = [
    "topic",
    "brief",
    "planned_local",
    "channel",
    "format",
    "objective_id",
    "kpi_key",
    "campaign_id",
    "pillar_key",
    "audience_segment_id",
    "opportunity_id",
  ];
  return order.filter((k) => k in changes).map((k) => [k, changes[k]]);
}

/** "Topic", "Time" and so on, for one line of a proposal or a revision. */
export const fieldName = (key: string): string => {
  const label = key === "planned_local" ? "time" : (FIELD_LABEL[key] ?? key);
  return label[0]!.toUpperCase() + label.slice(1);
};
