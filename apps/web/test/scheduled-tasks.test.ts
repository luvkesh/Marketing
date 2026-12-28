import { describe, expect, it } from "vitest";

import {
  cadenceSentence,
  cantChangeText,
  pausedReasonText,
  calendarDay,
  CHOICE,
  chosenKpis,
  digestPayload,
  morningPayload,
  myMorning,
  isTimeZone,
  kpiLabel,
  myDigest,
  periodLabel,
  reportCounts,
  resultHref,
  runReason,
  runSentence,
  scheduleInWords,
  taskPayload,
  taskSettings,
  timeChoices,
  updatePayload,
  when,
  zoneChoices,
  zoneGroups,
} from "@/lib/scheduled-tasks";

const form = (fields: Record<string, string | string[]>): FormData => {
  const f = new FormData();
  for (const [key, value] of Object.entries(fields)) {
    for (const v of Array.isArray(value) ? value : [value]) f.append(key, v);
  }
  return f;
};

const weekly = { kind: "results_report", cadence: "weekly", weekday: "1", time_of_day: "09:00", timezone: "Asia/Kolkata" };

describe("why a task can't be changed", () => {
  it("names the missing permission, or that someone else set it up", () => {
    const viewer = new Set(["analytics.read", "knowledge.read"]);
    expect(cantChangeText({ permission: "knowledge.write", kind: "trend_check" }, viewer)).toBe(
      "Your role can\u2019t change this task: it needs permission to change research and knowledge.",
    );
    // A viewer may see results: what they lack for someone else's results summary is report editing.
    expect(cantChangeText({ permission: "analytics.read", kind: "results_report" }, viewer)).toBe(
      "Someone else set this up: only they, or a person who may make and change reports, can change it.",
    );
    // Someone's own approval digest is theirs (or a team manager's), not every approver's.
    const approver = new Set(["approvals.decide"]);
    expect(cantChangeText({ permission: "approvals.decide", kind: "approval_digest" }, approver)).toBe(
      "This is someone\u2019s own approval digest: only they, or a person who may change the team\u2019s rights, can change it.",
    );
    // Never a permission key.
    expect(cantChangeText({ permission: "reports.write", kind: "results_report" }, viewer)).not.toContain("reports.write");
  });
});

describe("pausedReasonText", () => {
  it("never shows a permission key", () => {
    expect(
      pausedReasonText("The person it runs as no longer has the permission it needs (knowledge.write). Paused until someone resumes it."),
    ).toBe("The person it runs as no longer has the permission it needs. Paused until someone resumes it.");
    expect(pausedReasonText(null)).toBe("No reason was given.");
    expect(pausedReasonText("Paused from the chat.")).toBe("Paused from the chat.");
  });
});

describe("cadenceSentence", () => {
  it("says when it runs in the API's words, with the zone in words", () => {
    expect(cadenceSentence({ cadence: "weekly", time_of_day: "09:00", timezone: "Asia/Kolkata", weekday: 1 })).toBe(
      "every Monday at 09:00 (Kolkata time)",
    );
    expect(cadenceSentence({ cadence: "weekly", time_of_day: "18:30:00", timezone: "Europe/London", weekday: 7 })).toBe(
      "every Sunday at 18:30 (London time)",
    );
    expect(cadenceSentence({ cadence: "daily", time_of_day: "07:05", timezone: "UTC" })).toBe("every day at 07:05 (UTC)");
    expect(cadenceSentence({ cadence: "monthly", time_of_day: "09:00", timezone: "Asia/Kolkata", day_of_month: 28 })).toBe(
      "on day 28 of every month at 09:00 (Kolkata time)",
    );
  });
});

describe("taskPayload", () => {
  it("sends a weekly results summary with only what was chosen", () => {
    expect(taskPayload(form(weekly))).toEqual({
      body: { kind: "results_report", cadence: "weekly", weekday: 1, time_of_day: "09:00", timezone: "Asia/Kolkata", params: {} },
    });
    const chosen = taskPayload(form({ ...weekly, kpis: ["ctr", "impressions", "ctr"], period: "month", title: "  Monday   numbers " }));
    expect(chosen).toEqual({
      body: {
        kind: "results_report",
        cadence: "weekly",
        weekday: 1,
        time_of_day: "09:00",
        timezone: "Asia/Kolkata",
        title: "Monday numbers",
        params: { kpis: ["ctr", "impressions"], period: "month" },
      },
    });
  });

  it("leaves the time zone to the brand when it is empty, and names the day only for its cadence", () => {
    const daily = taskPayload(form({ ...weekly, cadence: "daily", timezone: "" }));
    expect(daily).toEqual({
      body: { kind: "results_report", cadence: "daily", time_of_day: "09:00", timezone: null, params: {} },
    });
    const monthly = taskPayload(form({ ...weekly, cadence: "monthly", day_of_month: "15" }));
    expect("body" in monthly && monthly.body.day_of_month).toBe(15);
    expect("body" in monthly && monthly.body.weekday).toBeUndefined();
  });

  it("sends a trend check's account and a question's words, and nothing of other kinds", () => {
    const id = "0f8fad5b-d9cb-469f-a165-70867728950e";
    expect(taskPayload(form({ ...weekly, kind: "trend_check", data_source_id: id, kpis: ["ctr"] }))).toMatchObject({
      body: { kind: "trend_check", params: { data_source_id: id } },
    });
    expect(taskPayload(form({ ...weekly, kind: "trend_check" }))).toMatchObject({ body: { params: {} } });
    // Scheduled from the chat only until its page exists.
    expect(taskPayload(form({ ...weekly, kind: "weekly_review" }))).toEqual({ error: "Choose what to schedule." });
    expect(
      taskPayload(form({ ...weekly, kind: "research_question", question: "  What do   families\nask about Goa? " })),
    ).toMatchObject({ body: { kind: "research_question", params: { question: "What do families ask about Goa?" } } });
  });

  it("says plainly what to fix", () => {
    expect(taskPayload(form({ ...weekly, kind: "sync" }))).toEqual({ error: "Choose what to schedule." });
    expect(taskPayload(form({ ...weekly, cadence: "hourly" }))).toEqual({ error: "Choose how often it runs." });
    expect(taskPayload(form({ ...weekly, time_of_day: "25:00" }))).toEqual({ error: "Choose a time of day, such as 09:00." });
    expect(taskPayload(form({ ...weekly, time_of_day: "" }))).toEqual({ error: "Choose a time of day, such as 09:00." });
    expect(taskPayload(form({ ...weekly, timezone: "Mars/Olympus" }))).toMatchObject({ error: expect.stringContaining("time zone") });
    expect(taskPayload(form({ ...weekly, weekday: "8" }))).toEqual({ error: "Choose the day of the week." });
    expect(taskPayload(form({ ...weekly, cadence: "monthly", day_of_month: "31" }))).toEqual({
      error: "Choose a day of the month from 1 to 28.",
    });
    const thirteen = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m"].map((x) => `kpi_${x}`);
    expect(taskPayload(form({ ...weekly, kpis: thirteen }))).toEqual({ error: "Choose at most 12 numbers." });
    expect(taskPayload(form({ ...weekly, kind: "research_question", question: "Hi" }))).toEqual({
      error: "Write the question, in 3 to 500 characters.",
    });
    expect(taskPayload(form({ ...weekly, kind: "trend_check", data_source_id: "not-an-id" }))).toEqual({
      error: "Choose a Google search account from the list.",
    });
    expect(taskPayload(form({ ...weekly, title: "x".repeat(201) }))).toEqual({ error: "A name has at most 200 characters." });
  });

  it("takes each KPI key once and drops anything that is not one", () => {
    expect(chosenKpis(form({ kpis: ["ctr", "ctr", "Bad Key", "engaged_sessions"] }))).toEqual(["ctr", "engaged_sessions"]);
  });
});

describe("time and periods", () => {
  it("knows IANA time zones", () => {
    expect(isTimeZone("Asia/Kolkata")).toBe(true);
    expect(isTimeZone("America/New_York")).toBe(true);
    expect(isTimeZone("Nowhere/Else")).toBe(false);
    expect(isTimeZone("")).toBe(false);
  });

  it("shows an instant in the task's time zone", () => {
    expect(when("2026-12-21T03:30:00Z", "Asia/Kolkata")).toBe("Mon 21 Dec 2026, 09:00 (Kolkata time)");
    expect(when("2026-12-21T03:30:00Z", "UTC")).toBe("Mon 21 Dec 2026, 03:30 (UTC)");
    // An unknown zone falls back to UTC rather than failing the page.
    expect(when("2026-12-21T03:30:00Z", "Nowhere/Else")).toBe("Mon 21 Dec 2026, 03:30 (UTC)");
    expect(when("2026-12-21T03:30:00Z", "America/New_York")).toBe("Sun 20 Dec 2026, 22:30 (New York time)");
    expect(scheduleInWords("every Monday at 09:00 (America/New_York)", "America/New_York")).toBe(
      "every Monday at 09:00 (New York time)",
    );
  });

  it("names a report's period", () => {
    expect(calendarDay("2026-12-08")).toBe("8 December 2026");
    expect(periodLabel({ period: "week", period_start: "2026-12-07", period_end: "2026-12-13" })).toBe(
      "7 December 2026 to 13 December 2026",
    );
    expect(periodLabel({ period: "month", period_start: "2026-11-01", period_end: "2026-11-30" })).toBe("November 2026");
  });
});

describe("reports and runs", () => {
  it("counts a report's numbers, unavailable never as zero", () => {
    expect(reportCounts([])).toBe("0 numbers");
    expect(reportCounts([{ status: "ok", value: "12" }])).toBe("1 number");
    expect(
      reportCounts([
        { status: "ok", value: "0" },
        { status: "unavailable", value: null },
        { status: "ok", value: null },
      ]),
    ).toBe("3 numbers, 2 unavailable");
  });

  it("says what a run did, or why it did not, without repeating the badge", () => {
    const run = (r: Partial<Parameters<typeof runSentence>[0]>) => ({ status: "succeeded" as const, result: null, reason: null, reason_code: null, ...r });
    expect(runSentence(run({ result: "Saved the results report." }))).toBe("Saved the results report.");
    expect(runSentence(run({ status: "skipped", reason: "Work is paused for this brand, so it did not run.", reason_code: "paused" }))).toBe(
      "Work is paused for this brand, so it did not run.",
    );
    expect(runSentence(run({ status: "failed" }))).toBe("No reason was given.");
    expect(runSentence(run({ status: "pending" }))).toBe("Running now.");
    // Older runs saved "KPIs"; the page says "numbers".
    expect(runSentence(run({ result: "Saved the report (3 KPIs, 1 unavailable)." }))).toBe("Saved the report (3 numbers, 1 unavailable).");
    expect(runSentence(run({ result: "Saved it (1 KPI)." }))).toBe("Saved it (1 number).");
  });

  it("puts a module's own wording in plain words, with the page that fixes it", () => {
    const base = "/o/1/b/2";
    const trend = runReason({ reason: "There are no Search Console query rows for this brand", reason_code: "no_query_data" }, base);
    expect(trend.text).toBe("No Google search account is connected yet, or it has no search numbers so far.");
    expect(trend.fix).toEqual({ href: `${base}/integrations`, label: "Connect one under Connected accounts" });
    const research = runReason({ reason: "Record or capture a source before asking the research agent", reason_code: "no_sources" }, base);
    expect(research.text).not.toMatch(/agent|query rows/);
    expect(research.fix?.href).toBe(`${base}/research`);
    const lost = runReason({ reason: "The person it runs as no longer has the permission it needs (knowledge.write).", reason_code: "permission_lost" }, base);
    expect(lost.text).not.toMatch(/knowledge\.write/);
    // A code without plain words of its own keeps the API's sentence.
    expect(runReason({ reason: "The brand is archived, so it did not run.", reason_code: "brand_archived" }, base)).toEqual({
      text: "The brand is archived, so it did not run.",
      fix: null,
    });
  });

  it("offers times in 24-hour steps and zones from a list", () => {
    const times = timeChoices();
    expect(times).toHaveLength(96);
    expect(times.slice(0, 2)).toEqual(["00:00", "00:15"]);
    expect(times.at(-1)).toBe("23:45");
    expect(timeChoices("08:37:00")).toContain("08:37");
    const zones = zoneChoices("Asia/Kolkata", "America/New_York").flatMap((g) => g.zones.map((z) => z.value));
    expect(zones).toEqual(expect.arrayContaining(["Asia/Kolkata", "America/New_York", "UTC"]));
    expect(zones).not.toContain("asia/kolkata");
    expect(zoneChoices("Mars/Olympus").flatMap((g) => g.zones.map((z) => z.value))).not.toContain("Mars/Olympus");
    const asia = zoneChoices("Asia/Kolkata").find((g) => g.region === "Asia");
    expect(asia?.zones.find((z) => z.value === "Asia/Kolkata")?.label).toBe("Kolkata");
  });

  it("an edit keeps the kind and sends the name only when it was changed", () => {
    const edit = (title: string) =>
      updatePayload(form({ ...weekly, cadence: "daily", title, title_was: "Weekly results report" }));
    const same = edit("Weekly results report");
    expect("body" in same && same.body).toEqual({ cadence: "daily", time_of_day: "09:00", timezone: "Asia/Kolkata", params: {} });
    const renamed = edit("Board numbers");
    expect("body" in renamed && renamed.body.title).toBe("Board numbers");
    expect("body" in renamed && "kind" in renamed.body).toBe(false);
    expect(updatePayload(form({ ...weekly, time_of_day: "9am" }))).toEqual({ error: "Choose a time of day, such as 09:00." });
  });

  it("does not promise a weekly question when any cadence can be chosen", () => {
    expect(CHOICE.research_question.title).not.toMatch(/every week/);
  });

  it("links to what a run made", () => {
    const base = "/o/1/b/2";
    expect(resultHref({ result_ref_type: "results_report", result_ref_id: "r1" }, base)).toBe(`${base}/reports/r1`);
    expect(resultHref({ result_ref_type: "research_question", result_ref_id: "q1" }, base)).toBe(`${base}/research/questions/q1`);
    expect(resultHref({ result_ref_type: null, result_ref_id: null }, base)).toBeNull();
    expect(resultHref({ result_ref_type: "something_new", result_ref_id: "x" }, base)).toBeNull();
  });

  it("names KPIs in plain words where the glossary has them", () => {
    expect(kpiLabel("impressions", "Impressions")).toBe("Times shown");
    expect(kpiLabel("engaged_sessions", "Engaged sessions")).toBe("Visits where people stayed");
    expect(kpiLabel("er_impressions", "Engagement rate by impressions")).toBe("Engagement rate by impressions");
    expect(kpiLabel("page_ctr", undefined)).toBe("How often people clicked");
    expect(kpiLabel("no_such_kpi", undefined)).toBe("no such kpi");
  });

  it("lists a task's own choices", () => {
    const names = { kpi: (k: string) => k.toUpperCase(), source: () => "Main site" };
    expect(taskSettings({ kind: "results_report", cadence: "monthly", params: {} }, names)).toEqual([
      ["Numbers", "The numbers your goals track when it runs, or the usual three"],
      ["Covers", "The last whole calendar month"],
    ]);
    expect(taskSettings({ kind: "results_report", cadence: "weekly", params: { kpis: ["ctr"], period: "month" } }, names)).toEqual([
      ["Numbers", "CTR"],
      ["Covers", "The last whole calendar month"],
    ]);
    expect(taskSettings({ kind: "trend_check", cadence: "weekly", params: { data_source_id: "s1" } }, names)).toEqual([
      ["Account", "Main site"],
    ]);
    expect(taskSettings({ kind: "research_question", cadence: "weekly", params: { question: "Why?" } }, names)).toEqual([
      ["Question", "Why?"],
    ]);
    expect(taskSettings({ kind: "weekly_review", cadence: "weekly", params: {} }, names)).toEqual([
      ["Covers", "The last whole week, Monday to Sunday"],
    ]);
  });
});

describe("the daily approval digest", () => {
  const form = (time?: string) => {
    const f = new FormData();
    if (time !== undefined) f.set("time_of_day", time);
    return f;
  };

  it("is a daily schedule at the chosen time, 09:00 when none is given", () => {
    expect(digestPayload(form("08:30"))).toEqual({
      body: { kind: "approval_digest", cadence: "daily", time_of_day: "08:30", timezone: null, params: {} },
    });
    expect(digestPayload(form())).toMatchObject({ body: { time_of_day: "09:00" } });
    expect(digestPayload(form("25:00"))).toEqual({ error: "Choose a time of day, such as 09:00." });
  });

  it("asks for the WhatsApp digest by its channel and tells the two apart", () => {
    const form = new FormData();
    form.set("time_of_day", "07:15");
    expect(digestPayload(form, "whatsapp")).toEqual({
      body: { kind: "approval_digest", cadence: "daily", time_of_day: "07:15", timezone: null, params: { channel: "whatsapp" } },
    });
    const tasks = [
      { kind: "approval_digest", created_by: "me", params: {} },
      { kind: "approval_digest", created_by: "me", params: { channel: "whatsapp" } },
      { kind: "approval_digest", created_by: "other", params: { channel: "whatsapp" } },
    ];
    expect(myDigest(tasks, "me")).toBe(tasks[0]);
    expect(myDigest(tasks, "me", "whatsapp")).toBe(tasks[1]);
    expect(myDigest(tasks.slice(0, 1), "me", "whatsapp")).toBeNull();
  });

  it("finds only the person's own digest", () => {
    const tasks = [
      { kind: "approval_digest", created_by: "other" },
      { kind: "results_report", created_by: "me" },
    ];
    expect(myDigest(tasks, "me")).toBeNull();
    expect(myDigest([...tasks, { kind: "approval_digest", created_by: "me" }], "me")).toEqual({
      kind: "approval_digest",
      created_by: "me",
    });
  });
});

describe("zoneGroups: each place once (R1-12)", () => {
  const values = (g: ReturnType<typeof zoneGroups>) => g.flatMap((r) => r.zones.map((z) => z.value));
  it("folds old names into today's and always offers UTC", () => {
    const zones = values(zoneGroups(["Asia/Calcutta", "Asia/Kolkata", "Asia/Katmandu", "Europe/Kiev", "Europe/London"], ["Asia/Kolkata"]));
    expect(zones).not.toContain("Asia/Calcutta");
    expect(zones).not.toContain("Asia/Katmandu");
    expect(zones).not.toContain("Europe/Kiev");
    expect(zones).toContain("Asia/Kathmandu");
    expect(zones).toContain("Europe/Kyiv");
    expect(zones).toContain("UTC");
    expect(new Set(zones).size).toBe(zones.length);
    // A brand saved with the old name keeps it, with no second Kolkata.
    expect(values(zoneGroups(["Asia/Kolkata", "Europe/London"], ["Asia/Calcutta"]))).toEqual(["Asia/Calcutta", "Europe/London", "UTC"]);
  });
});

describe("CHOICE (bug sweep T1-25)", () => {
  it("does not say every week for a task that may run every day or month", () => {
    expect(CHOICE.research_question.title).toBe("Ask research a question on a schedule");
  });
});

describe("The Daily Grow by email", () => {
  it("is a daily schedule at the chosen time, 08:00 when none is given", () => {
    const f = new FormData();
    expect(morningPayload(f)).toEqual({
      body: { kind: "daily_grow", cadence: "daily", time_of_day: "08:00", timezone: null, params: {} },
    });
    f.set("time_of_day", "7am");
    expect(morningPayload(f)).toEqual({ error: "Choose a time of day, such as 08:00." });
  });

  it("is the person's own: someone else's does not count", () => {
    const tasks = [
      { kind: "daily_grow", created_by: "other" },
      { kind: "approval_digest", created_by: "me" },
    ];
    expect(myMorning(tasks, "me")).toBeNull();
    expect(myMorning([...tasks, { kind: "daily_grow", created_by: "me" }], "me")).toEqual({ kind: "daily_grow", created_by: "me" });
  });
});
