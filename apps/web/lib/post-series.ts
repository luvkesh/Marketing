import type { Schemas } from "@mos/api-client";

import type { ArtName } from "./art";
import { todayIn } from "./when";

/**
 * The campaign creator (mos.planning.series): a campaign made of post series, each with a
 * schedule (which days) and a story (what each post does). The days and topics are worked
 * out by the API; this file holds the form's choices, its starting points and how the typed
 * text becomes the request.
 */

export type SeriesPartIn = Schemas["PostSeriesPartIn"];
export type SeriesSchedule = Schemas["PostSeriesScheduleIn"];
export type Story = SeriesPartIn["story"];
export type ScheduleKind = SeriesSchedule["kind"];
export type SeriesPreview = Schemas["PostSeriesPreviewOut"];
export type Series = Schemas["PostSeriesOut"];

export const MAX_PARTS = 4;
export const MAX_POSTS = 60;

export const STORIES: {
  value: Story;
  label: string;
  hint: string;
  art: ArtName;
}[] = [
  {
    value: "theme",
    label: "One theme, fresh each time",
    hint: "Foodie Friday, Tip Tuesday",
    art: "calendar",
  },
  {
    value: "build_up",
    label: "Build up to a reveal",
    hint: "A teaser, clues, then the big reveal",
    art: "sparkles",
  },
  {
    value: "explainer",
    label: "Explainers",
    hint: "One point per short video",
    art: "clapperboard",
  },
  {
    value: "before_events",
    label: "Before each event",
    hint: "Every match, show or sale",
    art: "flame",
  },
];
export const STORY_LABEL = Object.fromEntries(STORIES.map((s) => [s.value, s.label])) as Record<Story, string>;

/**
 * "When the posts go out". Short words, so the five fit one row of the switcher: longer ones
 * wrapped in Safari and left "Before events" alone on a second line of the track.
 */
export const SCHEDULES: { value: ScheduleKind; label: string }[] = [
  { value: "weekly", label: "Weekly" },
  { value: "daily", label: "Daily" },
  { value: "every_n_days", label: "Every few days" },
  { value: "dates", label: "On dates" },
  { value: "events", label: "Before events" },
];

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;

/** One series as the form holds it: text as typed, turned into the request by `toPart`. */
export interface PartDraft {
  name: string;
  story: Story;
  theme: string;
  notes: string;
  ideas: string;
  kind: ScheduleKind;
  start: string;
  end: string;
  count: string;
  weekdays: number[];
  every: string;
  dates: string;
  events: string;
  time: string;
  lead: string;
  channel: string;
  format: string;
}

export const blankPart = (over: Partial<PartDraft> = {}): PartDraft => ({
  name: "",
  story: "theme",
  theme: "",
  notes: "",
  ideas: "",
  kind: "weekly",
  start: "",
  end: "",
  count: "4",
  weekdays: [4],
  every: "1",
  dates: "",
  events: "",
  time: "11:00",
  lead: "3",
  channel: "instagram",
  format: "post",
  ...over,
});

export interface Starter {
  key: string;
  label: string;
  hint: string;
  art: ArtName;
  name: string;
  campaignType: Schemas["CampaignSeriesIn"]["campaign_type"];
  parts: PartDraft[];
}

/** The owner's three examples (2026-12-21), as starting points to change. */
export const STARTERS: Starter[] = [
  {
    key: "weekly",
    label: "A weekly theme",
    hint: "8 posts on 8 Fridays in a row",
    art: "calendar",
    name: "Foodie Friday",
    campaignType: "promotion",
    parts: [
      blankPart({
        name: "Foodie Friday",
        theme: "Foodie Friday",
        count: "8",
        weekdays: [4],
        time: "12:00",
      }),
    ],
  },
  {
    key: "events",
    label: "Before every match",
    hint: "A post a few hours before each game",
    art: "flame",
    name: "Cricket season",
    campaignType: "seasonal",
    parts: [
      blankPart({
        name: "Match days",
        story: "before_events",
        kind: "events",
        theme: "Match day",
        lead: "3",
      }),
    ],
  },
  {
    key: "reveal",
    label: "Reveal a new product",
    hint: "5 mystery posts, then 7 explainers over 2 weeks",
    art: "sparkles",
    name: "New product reveal",
    campaignType: "launch",
    parts: [
      blankPart({
        name: "The build-up",
        story: "build_up",
        kind: "daily",
        theme: "Our new product",
        count: "5",
        time: "18:00",
      }),
      blankPart({
        name: "Explainers",
        story: "explainer",
        kind: "every_n_days",
        theme: "Our new product",
        count: "7",
        every: "2",
        format: "reel",
        time: "18:00",
      }),
    ],
  },
];

const DAY = /^(\d{4})-(\d{2})-(\d{2})$|^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$/;
const TIME = /^(\d{1,2})[:.](\d{2})\s*(am|pm)?$/i;

const pad = (n: number) => String(n).padStart(2, "0");

/** "2027-03-28", "28/03/2027" or "28-3-2027" (day first, as in India) as 2027-03-28; else null. */
export function parseDay(text: string): string | null {
  const m = DAY.exec(text.trim());
  if (!m) return null;
  const [y, mo, d] = m[1] ? [Number(m[1]), Number(m[2]), Number(m[3])] : [Number(m[6]), Number(m[5]), Number(m[4])];
  const date = new Date(Date.UTC(y, mo - 1, d));
  if (date.getUTCFullYear() !== y || date.getUTCMonth() !== mo - 1 || date.getUTCDate() !== d) return null;
  return `${y}-${pad(mo)}-${pad(d)}`;
}

/** "19:30", "7.30 pm" or "7:30PM" as 19:30; else null. */
export function parseTime(text: string): string | null {
  const m = TIME.exec(text.trim());
  if (!m) return null;
  let h = Number(m[1]);
  const min = Number(m[2]);
  const half = m[3]?.toLowerCase();
  if (half) {
    if (h < 1 || h > 12) return null;
    h = (h % 12) + (half === "pm" ? 12 : 0);
  }
  if (h > 23 || min > 59) return null;
  return `${pad(h)}:${pad(min)}`;
}

export interface Parsed<T> {
  items: T[];
  /** Lines that could not be read, as "Line 3: …". */
  problems: string[];
}

/** Dates one per line or separated by commas. */
export function parseDates(text: string): Parsed<string> {
  const items: string[] = [];
  const problems: string[] = [];
  text
    .split(/[\n,]/)
    .map((s) => s.trim())
    .filter(Boolean)
    .forEach((s) => {
      const day = parseDay(s);
      if (day) items.push(day);
      else problems.push(`“${s}” is not a date (use 2027-03-28 or 28/03/2027).`);
    });
  return { items, problems };
}

/**
 * Events one per line: the date, the start time, then the name, e.g.
 * "28/03/2027 19:30 Mumbai Indians vs Chennai Super Kings" (a pasted fixture list works).
 */
export function parseEvents(text: string): Parsed<{ name: string; starts_at: string }> {
  const items: { name: string; starts_at: string }[] = [];
  const problems: string[] = [];
  text.split("\n").forEach((raw, i) => {
    const line = raw.trim();
    if (!line) return;
    const m = /^(\S+)\s+(\d{1,2}[:.]\d{2}(?:\s*[ap]m)?)\s+(.+)$/i.exec(line);
    const day = m ? parseDay(m[1]!) : null;
    const time = m ? parseTime(m[2]!) : null;
    const name = m?.[3]
      ?.replace(/^[-–:,\s]+/, "")
      .trim()
      .slice(0, 120);
    if (!day || !time || !name) {
      problems.push(`Line ${i + 1}: write the date, the start time, then the name (28/03/2027 19:30 MI vs CSK).`);
      return;
    }
    items.push({ name, starts_at: `${day}T${time}:00` });
  });
  return { items, problems };
}

const whole = (text: string) => {
  const n = Number(text);
  return Number.isInteger(n) && n > 0 ? n : null;
};

/** The request for one series, and what in the typed text could not be read. */
export function toPart(d: PartDraft): {
  part: SeriesPartIn;
  problems: string[];
} {
  const problems: string[] = [];
  const schedule: SeriesSchedule = {
    kind: d.kind,
    post_time: d.time || "11:00",
    every: 1,
    lead_hours: 3,
  };
  if (d.kind === "daily" || d.kind === "weekly" || d.kind === "every_n_days") {
    if (d.start) schedule.start_date = d.start;
    if (d.end) schedule.end_date = d.end;
    const count = d.count.trim() ? whole(d.count) : null;
    const badCount = d.count.trim() !== "" && (count === null || count > MAX_POSTS);
    if (badCount) problems.push(`How many posts: a number from 1 to ${MAX_POSTS}.`);
    if (count) schedule.count = count;
    // One message for the count: a wrong number already says what to write.
    if (!count && !d.end && !badCount) problems.push("Say how many posts, or the day the series ends.");
    if (d.start && d.end && d.end < d.start) problems.push("The last day is before the first day.");
  }
  if (d.kind === "weekly") {
    schedule.weekdays = [...d.weekdays].sort();
    const every = d.every.trim() ? whole(d.every) : 1;
    if (!every || every > 60) problems.push("Every how many weeks: a number from 1 to 60.");
    schedule.every = every ?? 1;
    if (d.weekdays.length === 0) problems.push("Choose at least one day of the week.");
  }
  if (d.kind === "every_n_days") {
    const every = whole(d.every);
    if (!every || every > 60) problems.push("Every how many days: a number from 1 to 60.");
    schedule.every = every ?? 1;
  }
  if (d.kind === "dates") {
    const dates = parseDates(d.dates);
    problems.push(...dates.problems);
    if (dates.items.length === 0 && dates.problems.length === 0) problems.push("Add the dates of the posts.");
    schedule.dates = dates.items;
  }
  if (d.kind === "events") {
    const events = parseEvents(d.events);
    problems.push(...events.problems);
    if (events.items.length === 0 && events.problems.length === 0) problems.push("Add the events, one per line.");
    schedule.events = events.items;
    const lead = Number(d.lead);
    if (!Number.isInteger(lead) || lead < 0 || lead > 72) problems.push("Hours before each event: 0 to 72.");
    else schedule.lead_hours = lead;
  }
  if (!d.theme.trim()) problems.push("Say what the series is about.");
  const ideas = d.ideas.split("\n").map((s) => s.trim().slice(0, 200));
  while (ideas.length && !ideas[ideas.length - 1]) ideas.pop();
  return {
    part: {
      name: d.name.trim().slice(0, 200),
      story: d.story,
      theme: d.theme.trim().slice(0, 200),
      notes: d.notes.trim() || null,
      ideas: ideas.slice(0, MAX_POSTS),
      schedule,
      channel: d.channel,
      format: d.format,
    },
    problems,
  };
}

/** A series' posts as they stand: cancelled ones are not counted as posts ("7 posts, 1
 * cancelled"). Without its posts, the number it was planned with. */
export function postsLabel(s: Pick<Series, "post_count"> & { posts?: Series["posts"] }): string {
  const n = (k: number) => (k === 1 ? "1 post" : `${k} posts`);
  if (!s.posts) return n(s.post_count);
  const cancelled = s.posts.filter((p) => p.status === "cancelled").length;
  const live = s.posts.length - cancelled;
  if (!cancelled) return n(live);
  if (!live) return cancelled === 1 ? "its post cancelled" : `all ${cancelled} posts cancelled`;
  return `${n(live)}, ${cancelled} cancelled`;
}

/** How a saved series' days read: "Fridays, 8 posts" or "3 hours before each of 10 events". */
export function scheduleLabel(s: Series): string {
  const sch = s.schedule as Record<string, unknown>;
  const posts = postsLabel(s);
  if (s.schedule_kind === "weekly") {
    const days = ((sch.weekdays as number[] | undefined) ?? []).map((d) => `${WEEKDAYS[d]}s`);
    const every = Number(sch.every_weeks ?? 1);
    const list = days.length > 1 ? `${days.slice(0, -1).join(", ")} and ${days.at(-1)}` : (days[0] ?? "Some days");
    return `${list}${every > 1 ? `, every ${every} weeks` : ""} · ${posts}`;
  }
  if (s.schedule_kind === "daily") return `Every day · ${posts}`;
  if (s.schedule_kind === "every_n_days") return `Every ${String(sch.every_days ?? 1)} days · ${posts}`;
  if (s.schedule_kind === "events") {
    const lead = Number(sch.lead_hours ?? 0);
    return `${lead === 1 ? "1 hour" : `${lead} hours`} before each event · ${posts}`;
  }
  return `Chosen dates · ${posts}`;
}

/** A series on its campaign's tile: "Teasers: a build-up to a reveal, every day · 5 posts".
 * The story is left out when the series is named after it ("Explainers: explainers") and when
 * the days already say it ("3 hours before each event" says "before each event"). */
export function seriesLine(s: Series): string {
  const story = STORY_LABEL[s.story].toLowerCase();
  const when = scheduleLabel(s).replace(/^(Every|Chosen)\b/, (w) => w.toLowerCase());
  const named = s.name.trim().toLowerCase();
  const said = (named && (named === story || story.startsWith(named))) || when.toLowerCase().includes(story);
  return said ? `${s.name}: ${when}` : `${s.name}: ${story}, ${when}`;
}

/** A wall-clock time from the API ("2027-03-28T15:30:00") as "Sun 28 Mar, 15:30": the 24-hour
 * clock, as the Calendar shows the same posts. With `thisYear`, a time in another year says
 * its year ("Sat, 25 Dec 2027, 12:00"). */
export function wallClock(local: string, thisYear?: number): string {
  const [day, time = "00:00"] = local.split("T");
  const date = new Date(`${day}T00:00:00Z`);
  const [h, m] = time.split(":").map(Number);
  const when = date.toLocaleDateString("en-IN", {
    timeZone: "UTC",
    weekday: "short",
    day: "numeric",
    month: "short",
  });
  const year = thisYear !== undefined && date.getUTCFullYear() !== thisYear ? ` ${date.getUTCFullYear()}` : "";
  return `${when}${year}, ${pad(h ?? 0)}:${pad(m ?? 0)}`;
}

/**
 * A post's time as the preview lists it, with the year only when it is not this year in the
 * business's zone (not the browser's: on 31 Dec in New York it is already 1 Jan in India).
 */
export function postWhen(local: string, timeZone: string, now: Date = new Date()): string {
  return wallClock(local, Number(todayIn(timeZone, now).slice(0, 4)));
}
