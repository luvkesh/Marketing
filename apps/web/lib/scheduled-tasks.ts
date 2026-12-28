/**
 * Scheduled tasks and the results reports they save (`mos.scheduled_tasks`, asked by the
 * owner on 2026-12-17: "set scheduled tasks", "reports"). Pure helpers shared by the
 * Scheduled tasks and Saved reports pages and their server actions.
 */
import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import { glossaryEntry, GLOSSARY } from "./glossary";
import { zoneName } from "./when";

export type Task = Schemas["ScheduledTaskOut"];
export type TaskIn = Schemas["ScheduledTaskIn"];
export type TaskUpdate = Schemas["ScheduledTaskUpdateIn"];
export type Run = Schemas["ScheduledTaskRunOut"];
export type Kind = Schemas["ScheduledTaskKindOut"];
export type Report = Schemas["ResultsReportOut"];
export type KindKey = Task["kind"];
export type Cadence = Task["cadence"];
export type ReportPeriod = Report["period"];

/**
 * The kinds a person can start here. The weekly marketing review can be scheduled from the
 * chat; it joins this list once its own page (backlog H.5.5) shows what each review found.
 */
export const KIND_KEYS: readonly KindKey[] = ["results_report", "trend_check", "research_question"];
export const CADENCES: readonly Cadence[] = ["daily", "weekly", "monthly"];
/** ISO weekdays, 1 = Monday (the API's `weekday`). */
export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;
/** Every month has these days, so a monthly task never skips a month (cadence.LAST_DAY_OF_MONTH). */
export const LAST_DAY_OF_MONTH = 28;
/** mos.scheduled_tasks.kinds.MAX_KPIS and service.MAX_ACTIVE. */
export const MAX_KPIS = 12;
export const MAX_ACTIVE = 20;
export const DEFAULT_TIME = "09:00";

/**
 * The plain choices that start a new task. A results summary is saved under Saved reports,
 * not emailed, so its label says "get", not "send". Only the approval digest and The Daily
 * Grow are emailed, each turned on from its own page (Approvals, The Daily Grow).
 */
export const CHOICE: Record<KindKey, { title: string; detail: string }> = {
  results_report: {
    title: "Get a results summary",
    detail: "Your main numbers for the last whole week or month, saved under Saved reports.",
  },
  trend_check: {
    title: "Check for rising searches",
    detail: "Looks through your Google search numbers for searches that are growing or new.",
  },
  research_question: {
    title: "Ask research a question on a schedule",
    detail: "Your AI researcher answers from your sources. What it finds waits in Research for you to accept.",
  },
  weekly_review: {
    title: "Get a weekly marketing review",
    detail: "Last week against the week before, and the top three things to do next.",
  },
  ai_search_check: {
    title: "Check if AI assistants name you",
    detail: "Asks ChatGPT, Gemini, Perplexity, Claude and DeepSeek your customers' questions each week. The answers are samples.",
  },
  approval_digest: {
    title: "Email me what waits for my approval",
    detail: "An email on each day that something waits for your yes, with a link to each request.",
  },
  daily_grow: {
    title: "Email me The Daily Grow each morning",
    detail: "Yesterday's numbers, money and sales, what waits for you and what to do today, in your inbox.",
  },
};

/** What each kind is called on a task card. */
export const KIND_LABEL: Record<KindKey, string> = {
  results_report: "Results summary",
  trend_check: "Rising searches check",
  research_question: "Research question",
  weekly_review: "Weekly marketing review",
  ai_search_check: "AI search check",
  approval_digest: "Approval digest",
  daily_grow: "The Daily Grow by email",
};

/** The permission each kind needs, in words ("Needs permission to …"). */
export const PERMISSION_LABEL: Record<string, string> = {
  "analytics.read": "see results",
  "knowledge.write": "change research and knowledge",
  "approvals.decide": "approve requests",
};

/**
 * Why this person may not change a task: their role lacks the kind's permission, or (with
 * it) someone else set the task up, which also needs what the API's `others` names:
 * `members.manage` for someone's own approval digest, else `reports.write`.
 */
export function cantChangeText(task: Pick<Task, "permission" | "kind">, rights: ReadonlySet<string>): string {
  if (!rights.has(task.permission)) {
    return `Your role can\u2019t change this task: it needs permission to ${PERMISSION_LABEL[task.permission] ?? "do this kind of task"}.`;
  }
  if (task.kind === "approval_digest") {
    return "This is someone\u2019s own approval digest: only they, or a person who may change the team\u2019s rights, can change it.";
  }
  if (task.kind === "daily_grow") {
    return "This is someone\u2019s own morning email: only they, or a person who may change the team\u2019s rights, can change it.";
  }
  return "Someone else set this up: only they, or a person who may make and change reports, can change it.";
}

/**
 * Why a task is paused, as shown on Schedules. Older runner pauses named the permission key
 * in brackets ("… the permission it needs (knowledge.write)."): the key is left out.
 */
export function pausedReasonText(reason: string | null | undefined): string {
  if (!reason) return "No reason was given.";
  return reason.replace(/\s*\([a-z_]+\.[a-z_]+\)/g, "");
}

export const TASK_STATUS: Record<Task["status"], { label: string; tone: Tone }> = {
  active: { label: "Active", tone: "success" },
  paused: { label: "Paused", tone: "warning" },
};

export const RUN_STATUS: Record<Run["status"], { label: string; tone: Tone }> = {
  pending: { label: "Running", tone: "info" },
  succeeded: { label: "Done", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  skipped: { label: "Skipped", tone: "warning" },
};

export const TRIGGER_LABEL: Record<Run["trigger"], string> = {
  schedule: "On schedule",
  manual: "Started with Run now",
};

export const PERIOD_CHOICE: Record<"" | ReportPeriod, string> = {
  "": "As it runs (monthly: a month, else a week)",
  week: "The last whole week (Monday to Sunday)",
  month: "The last whole calendar month",
};

/** "09:00:00" or "09:00" → "09:00". */
export function hhmm(time: string): string {
  return time.slice(0, 5);
}

/**
 * When a task runs, in the API's words (mos.scheduled_tasks.cadence.describe) with the zone
 * named in words: "every Monday at 09:00 (Kolkata time)". Used for the form's preview.
 */
export function cadenceSentence(s: {
  cadence: Cadence;
  time_of_day: string;
  timezone: string;
  weekday?: number | null;
  day_of_month?: number | null;
}): string {
  const at = `${hhmm(s.time_of_day)} (${zoneName(s.timezone)})`;
  if (s.cadence === "daily") return `every day at ${at}`;
  if (s.cadence === "weekly") return `every ${WEEKDAYS[(s.weekday ?? 1) - 1] ?? WEEKDAYS[0]} at ${at}`;
  return `on day ${s.day_of_month ?? 1} of every month at ${at}`;
}

/**
 * The API's schedule sentence ("every Monday at 09:00 (America/New_York)") with its zone in
 * words: "every Monday at 09:00 (New York time)".
 */
export function scheduleInWords(schedule: string, timezone: string): string {
  return timezone ? schedule.replace(`(${timezone})`, `(${zoneName(timezone)})`) : schedule;
}

/**
 * Old names some browsers still list (Chromium gives Asia/Calcutta, not Asia/Kolkata), with
 * today's name: the list shows each place once, by its current name.
 */
const ZONE_ALIASES: Readonly<Record<string, string>> = {
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Asia/Rangoon": "Asia/Yangon",
  "Europe/Kiev": "Europe/Kyiv",
  "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
  "Atlantic/Faeroe": "Atlantic/Faroe",
  "Pacific/Ponape": "Pacific/Pohnpei",
  "Pacific/Truk": "Pacific/Chuuk",
  "America/Godthab": "America/Nuuk",
  "Etc/UTC": "UTC",
};

/** Today's name of a zone (an old alias becomes the current one). */
export const canonicalZone = (zone: string): string => ZONE_ALIASES[zone] ?? zone;

/** Whether the runtime knows this IANA time zone name. */
export function isTimeZone(name: string): boolean {
  if (!name || name.length > 64) return false;
  try {
    new Intl.DateTimeFormat("en", { timeZone: name });
    return true;
  } catch {
    return false;
  }
}

/** Times of day the form offers, every quarter of an hour, in 24-hour time like every sentence. */
export function timeChoices(current?: string | null): string[] {
  const steps = Array.from({ length: 96 }, (_, i) => `${String(Math.floor(i / 4)).padStart(2, "0")}:${String((i % 4) * 15).padStart(2, "0")}`);
  const own = current ? hhmm(current) : null;
  return own && !steps.includes(own) ? [...steps, own].sort() : steps;
}

/**
 * The time zones the form offers, grouped by region ("Asia" → "Kolkata"), from the browser's
 * own list, with the brand's and the task's zone always in it. Picking from a list means a
 * zone the API does not know cannot be typed (it reads names exactly, case and all).
 */
export function zoneChoices(...always: (string | null | undefined)[]): { region: string; zones: { value: string; label: string }[] }[] {
  let listed: string[] = [];
  try {
    listed = Intl.supportedValuesOf("timeZone");
  } catch {
    listed = [];
  }
  return zoneGroups(listed, always);
}

/** Pure part of `zoneChoices`, for tests. Safari lists old names beside today's (Asia/Calcutta
 * and Asia/Kolkata): each place is offered once, by today's name, unless the brand or the
 * task was saved with the old one. */
export function zoneGroups(
  listed: readonly string[],
  always: readonly (string | null | undefined)[],
): { region: string; zones: { value: string; label: string }[] }[] {
  const kept = always.filter((z): z is string => !!z && isTimeZone(z));
  const places = new Set(kept.map(canonicalZone));
  const named = [...listed, "UTC"].map((z) => {
    const now = canonicalZone(z);
    // The current name only if this runtime knows it (an old runtime may know only the alias).
    return now !== z && !isTimeZone(now) ? z : now;
  });
  const all = [...new Set([...kept, ...named.filter((z) => !places.has(canonicalZone(z)))])];
  const groups = new Map<string, { value: string; label: string }[]>();
  for (const zone of all) {
    const slash = zone.indexOf("/");
    const region = slash > 0 ? zone.slice(0, slash) : "Other";
    const label = (slash > 0 ? zone.slice(slash + 1) : zone).replaceAll("_", " ").replaceAll("/", " – ");
    groups.set(region, [...(groups.get(region) ?? []), { value: zone, label }]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => (a === "Other" ? 1 : b === "Other" ? -1 : a.localeCompare(b)))
    .map(([region, zones]) => ({ region, zones: zones.sort((a, b) => a.label.localeCompare(b.label)) }));
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;
const KPI_KEY = /^[a-z][a-z0-9_]*$/;

const field = (form: FormData, key: string): string => String(form.get(key) ?? "").trim();

/** The numbers ticked for a results summary, each once, in the order shown. */
export function chosenKpis(form: FormData): string[] {
  return [...new Set(form.getAll("kpis").map((v) => String(v).trim()))].filter((k) => KPI_KEY.test(k));
}

/**
 * The "New scheduled task" form as the API's `ScheduledTaskIn`, or what to fix in plain
 * words. Only the chosen kind's parameters are sent; the time zone may be left out (the
 * API then uses the brand's).
 */
export function taskPayload(form: FormData): { body: TaskIn } | { error: string } {
  const kind = field(form, "kind") as KindKey;
  if (!KIND_KEYS.includes(kind)) return { error: "Choose what to schedule." };
  const cadence = field(form, "cadence") as Cadence;
  if (!CADENCES.includes(cadence)) return { error: "Choose how often it runs." };
  const time = field(form, "time_of_day");
  if (!TIME.test(time)) return { error: "Choose a time of day, such as 09:00." };
  const timezone = field(form, "timezone");
  if (timezone && !isTimeZone(timezone)) {
    return { error: "That time zone is not known. Use a name such as Asia/Kolkata or Europe/London." };
  }
  const body: TaskIn = { kind, cadence, time_of_day: time, timezone: timezone || null, params: {} };
  if (cadence === "weekly") {
    const weekday = Number(field(form, "weekday"));
    if (!Number.isInteger(weekday) || weekday < 1 || weekday > 7) return { error: "Choose the day of the week." };
    body.weekday = weekday;
  }
  if (cadence === "monthly") {
    const day = Number(field(form, "day_of_month"));
    if (!Number.isInteger(day) || day < 1 || day > LAST_DAY_OF_MONTH) {
      return { error: `Choose a day of the month from 1 to ${LAST_DAY_OF_MONTH}.` };
    }
    body.day_of_month = day;
  }
  const title = field(form, "title").split(/\s+/).join(" ");
  if (title) {
    if (title.length > 200) return { error: "A name has at most 200 characters." };
    body.title = title;
  }
  if (kind === "results_report") {
    const kpis = chosenKpis(form);
    if (kpis.length > MAX_KPIS) return { error: `Choose at most ${MAX_KPIS} numbers.` };
    const period = field(form, "period");
    body.params = {
      ...(kpis.length ? { kpis } : {}),
      ...(period === "week" || period === "month" ? { period } : {}),
    };
  } else if (kind === "trend_check") {
    const source = field(form, "data_source_id");
    if (source && !UUID.test(source)) return { error: "Choose a Google search account from the list." };
    body.params = source ? { data_source_id: source } : {};
  } else {
    const question = field(form, "question").split(/\s+/).join(" ");
    if (question.length < 3 || question.length > 500) return { error: "Write the question, in 3 to 500 characters." };
    body.params = { question };
  }
  return { body };
}

/**
 * The "Edit" form (the same form, prefilled) as the API's `ScheduledTaskUpdateIn`: the kind
 * stays, and the name is sent only when the person changed it (`title_was` holds the name it
 * had), so a name the app made keeps following what the task does.
 */
export function updatePayload(form: FormData): { body: TaskUpdate } | { error: string } {
  const parsed = taskPayload(form);
  if ("error" in parsed) return parsed;
  const { params, cadence, time_of_day, timezone, weekday, day_of_month, title } = parsed.body;
  const was = field(form, "title_was").split(/\s+/).join(" ");
  const body: TaskUpdate = { params, cadence, time_of_day, timezone };
  if (weekday !== undefined) body.weekday = weekday;
  if (day_of_month !== undefined) body.day_of_month = day_of_month;
  if (title && title !== was) body.title = title;
  return { body };
}

/** An instant in the task's time zone, with the zone in words: "Mon 22 Dec 2026, 09:00 (Kolkata time)". */
export function when(iso: string, timezone: string): string {
  const zone = isTimeZone(timezone) ? timezone : "UTC";
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone,
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(iso));
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("weekday")} ${get("day")} ${get("month")} ${get("year")}, ${get("hour")}:${get("minute")} (${zoneName(zone)})`;
}

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/** "2026-12-08" → "8 December 2026" (a calendar date, so no time zone is involved). */
export function calendarDay(date: string): string {
  const [y, m, d] = date.split("-").map(Number);
  if (!y || !m || !d) return date;
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

/** "November 2026", or "8 December 2026 to 14 December 2026" for a week. */
export function periodLabel(r: Pick<Report, "period" | "period_start" | "period_end">): string {
  if (r.period === "month") {
    const [y, m] = r.period_start.split("-").map(Number);
    return y && m ? `${MONTHS[m - 1]} ${y}` : r.period_start;
  }
  return `${calendarDay(r.period_start)} to ${calendarDay(r.period_end)}`;
}

/** "3 numbers, 1 unavailable" from the report's own values. */
export function reportCounts(kpis: readonly Pick<Report["kpis"][number], "status" | "value">[]): string {
  const total = kpis.length;
  const missing = kpis.filter((k) => k.status !== "ok" || k.value === null).length;
  const numbers = `${total} number${total === 1 ? "" : "s"}`;
  return missing ? `${numbers}, ${missing} unavailable` : numbers;
}

/**
 * Why a run was skipped or failed, in plain words, for the codes whose API sentence is a
 * module's own wording ("no Search Console query rows", "the research agent"), with the page
 * that fixes it (under the brand). Other codes keep the API's sentence, already plain.
 */
export const RUN_REASON: Record<string, { text: string; fix?: { path: string; label: string } }> = {
  no_query_data: {
    text: "No Google search account is connected yet, or it has no search numbers so far.",
    fix: { path: "integrations", label: "Connect one under Connected accounts" },
  },
  not_enough_days: {
    text: "Your Google search numbers do not cover enough days yet to compare two weeks. It tries again next time.",
  },
  no_query_page_data: {
    text: "Your Google search numbers have no pages yet. It tries again next time.",
  },
  no_sources: {
    text: "Research has no sources to answer from yet.",
    fix: { path: "research", label: "Add a source in Research" },
  },
  too_many_questions: {
    text: "There are already as many open questions as can be worked on at once, so it waits until next time.",
  },
  no_questions: {
    text: "Your AI search list has no questions yet.",
    fix: { path: "ai-search", label: "Add questions under AI search" },
  },
  checked_today: { text: "It already checked today." },
  no_assistant_reachable: { text: "None of the AI assistants could be reached. It tries again next time." },
  nothing_waiting: { text: "Nothing waited for your approval, so nothing was sent." },
  already_made: { text: "It was already sent today." },
  permission_lost: {
    text: "The person it runs as no longer has the permission it needs.",
    fix: { path: "team", label: "See roles under Team" },
  },
};

/** Why a run did not do its work, in plain words, and the page that fixes it, if any. */
export function runReason(
  run: Pick<Run, "reason" | "reason_code">,
  base: string,
): { text: string; fix: { href: string; label: string } | null } {
  const plain = run.reason_code ? RUN_REASON[run.reason_code] : undefined;
  const text = plain?.text ?? run.reason ?? "No reason was given.";
  return { text, fix: plain?.fix ? { href: `${base}/${plain.fix.path}`, label: plain.fix.label } : null };
}

/**
 * What the last run did, or why it did not, in one line. Shown beside the run's badge
 * ("Skipped", "Failed"), so the reason is not prefixed with the status again.
 */
export function runSentence(run: Pick<Run, "status" | "result" | "reason" | "reason_code">): string {
  if (run.status === "pending") return "Running now.";
  // Runs saved before the API said "numbers" read "(3 KPIs, 1 unavailable)".
  if (run.status === "succeeded") return run.result?.replace(/\b(\d+) KPIs?\b/g, (_, n: string) => `${n} number${n === "1" ? "" : "s"}`) ?? "Done.";
  return runReason(run, "").text;
}

/**
 * A KPI's name in plain words: the glossary's words when the registry key is itself a
 * glossary term ("impressions" → "Times shown"), else the registry's name. The platform's
 * term stays a hover away through `GlossaryTerm`.
 */
export function kpiLabel(key: string, registryName: string | undefined): string {
  const own = (GLOSSARY as Record<string, { plain: string }>)[key];
  if (own) return own.plain;
  return registryName ?? glossaryEntry(key)?.plain ?? key.replaceAll("_", " ");
}

/** The reason the pause form sends when the person writes none (the API needs one). */
export const DEFAULT_PAUSE_REASON = "Paused from the Scheduled tasks page.";

/** Where what a run made can be opened, if anywhere. */
export function resultHref(run: Pick<Run, "result_ref_type" | "result_ref_id">, base: string): string | null {
  if (!run.result_ref_id) return null;
  if (run.result_ref_type === "results_report") return `${base}/reports/${run.result_ref_id}`;
  if (run.result_ref_type === "research_question") return `${base}/research/questions/${run.result_ref_id}`;
  return null;
}

/** The link text for what a run made. */
export const RESULT_LINK: Record<string, string> = {
  results_report: "Open the report",
  research_question: "Open the question",
};

/** A task's own choices, as label and value pairs for its details. */
export function taskSettings(
  task: Pick<Task, "kind" | "params" | "cadence">,
  names: { kpi: (key: string) => string; source: (id: string) => string },
): [string, string][] {
  const p = task.params;
  if (task.kind === "results_report") {
    const kpis = Array.isArray(p.kpis) ? p.kpis.map(String) : [];
    const period = p.period === "week" || p.period === "month" ? p.period : "";
    return [
      ["Numbers", kpis.length ? kpis.map(names.kpi).join(", ") : "The numbers your goals track when it runs, or the usual three"],
      ["Covers", period ? PERIOD_CHOICE[period] : task.cadence === "monthly" ? PERIOD_CHOICE.month : PERIOD_CHOICE.week],
    ];
  }
  if (task.kind === "trend_check") {
    const source = typeof p.data_source_id === "string" ? p.data_source_id : null;
    return [["Account", source ? names.source(source) : "The brand's only Google search account"]];
  }
  if (task.kind === "weekly_review") return [["Covers", "The last whole week, Monday to Sunday"]];
  if (task.kind === "ai_search_check") return [["Asks", "Every question on your AI search list"]];
  if (task.kind === "daily_grow") {
    return [["Sends", "The Daily Grow by email to the person it runs as, each morning, with yesterday's live numbers"]];
  }
  if (task.kind === "approval_digest") {
    return [
      [
        "Sends",
        digestChannel(p) === "whatsapp"
          ? "A WhatsApp message to the person it runs as, only on days when something waits for them"
          : "An email to the person it runs as, only on days when something waits for them",
      ],
    ];
  }
  return [["Question", typeof p.question === "string" ? p.question : "—"]];
}

export type DigestChannel = "email" | "whatsapp";

/** The body that turns on a person's daily approval digest at a time of day, or why not. */
export function digestPayload(form: FormData, channel: DigestChannel = "email"): { body: TaskIn } | { error: string } {
  const time = field(form, "time_of_day") || DEFAULT_TIME;
  if (!TIME.test(time)) return { error: "Choose a time of day, such as 09:00." };
  // Email is the kind's default, so its schedules keep the empty params they always had.
  const params = channel === "whatsapp" ? { channel } : {};
  return { body: { kind: "approval_digest", cadence: "daily", time_of_day: time, timezone: null, params } };
}

/** The channel a digest schedule sends on (email when it names none). */
export function digestChannel(params: unknown): DigestChannel {
  return typeof params === "object" && params !== null && (params as { channel?: unknown }).channel === "whatsapp"
    ? "whatsapp"
    : "email";
}

/** The signed-in person's own digest schedule on a channel among a brand's tasks, if they have one. */
export function myDigest<T extends { kind: string; created_by: string; params?: unknown }>(
  tasks: readonly T[],
  me: string,
  channel: DigestChannel = "email",
): T | null {
  return (
    tasks.find((t) => t.kind === "approval_digest" && t.created_by === me && digestChannel(t.params) === channel) ?? null
  );
}

/** The Daily Grow's morning email is best at 8 in the morning. */
export const MORNING_TIME = "08:00";

/** The body that turns on a person's own morning email of The Daily Grow, or why not. */
export function morningPayload(form: FormData): { body: TaskIn } | { error: string } {
  const time = field(form, "time_of_day") || MORNING_TIME;
  if (!TIME.test(time)) return { error: "Choose a time of day, such as 08:00." };
  return { body: { kind: "daily_grow", cadence: "daily", time_of_day: time, timezone: null, params: {} } };
}

/** The signed-in person's own morning email schedule among a brand's tasks, if they have one. */
export function myMorning<T extends { kind: string; created_by: string }>(tasks: readonly T[], me: string): T | null {
  return tasks.find((t) => t.kind === "daily_grow" && t.created_by === me) ?? null;
}
