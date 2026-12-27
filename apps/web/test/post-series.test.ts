import { describe, expect, it } from "vitest";

import { blankPart, parseDates, parseDay, parseEvents, parseTime, postsLabel, SCHEDULES, scheduleLabel, seriesLine, STARTERS, toPart, wallClock, postWhen, type Series } from "@/lib/post-series";

describe("campaign creator text", () => {
  it("reads dates the Indian way and the ISO way", () => {
    expect(parseDay("2027-03-28")).toBe("2027-03-28");
    expect(parseDay("28/03/2027")).toBe("2027-03-28");
    expect(parseDay("5-4-2027")).toBe("2027-04-05");
    expect(parseDay("31/02/2027")).toBeNull();
    expect(parseDay("March 28")).toBeNull();
  });

  it("reads 24-hour and am/pm times", () => {
    expect(parseTime("19:30")).toBe("19:30");
    expect(parseTime("7.30 pm")).toBe("19:30");
    expect(parseTime("12:05AM")).toBe("00:05");
    expect(parseTime("25:00")).toBeNull();
    expect(parseTime("13:00 pm")).toBeNull();
  });

  it("reads a pasted fixture list and names the lines it cannot read", () => {
    const { items, problems } = parseEvents("28/03/2027 19:30 Mumbai Indians vs Chennai\n\n2027-04-02 3:30 pm - MI vs RCB\nMI vs KKR soon");
    expect(items).toEqual([
      { name: "Mumbai Indians vs Chennai", starts_at: "2027-03-28T19:30:00" },
      { name: "MI vs RCB", starts_at: "2027-04-02T15:30:00" },
    ]);
    expect(problems).toHaveLength(1);
    expect(problems[0]).toMatch(/^Line 4:/);
    expect(parseDates("2027-01-01, 08/01/2027\nnope")).toEqual({
      items: ["2027-01-01", "2027-01-08"],
      problems: ["“nope” is not a date (use 2027-03-28 or 28/03/2027)."],
    });
  });

  it("turns the form into the request", () => {
    const { part, problems } = toPart(STARTERS[0]!.parts[0]!);
    expect(problems).toEqual([]);
    expect(part.schedule).toMatchObject({
      kind: "weekly",
      weekdays: [4],
      count: 8,
      every: 1,
      post_time: "12:00",
    });
    expect(part.ideas).toEqual([]);

    const ideas = toPart(blankPart({ theme: "Tips", ideas: "\nPaneer tikka\n\n" }));
    expect(ideas.part.ideas).toEqual(["", "Paneer tikka"]);

    expect(toPart(blankPart({ theme: "", count: "" })).problems).toEqual([
      "Say how many posts, or the day the series ends.",
      "Say what the series is about.",
    ]);
    expect(toPart(blankPart({ theme: "x", weekdays: [] })).problems).toEqual(["Choose at least one day of the week."]);
    const events = toPart(
      blankPart({
        theme: "Match day",
        story: "before_events",
        kind: "events",
        events: "28/03/2027 19:30 MI vs CSK",
        lead: "4",
      }),
    );
    expect(events.problems).toEqual([]);
    expect(events.part.schedule).toMatchObject({
      events: [{ name: "MI vs CSK", starts_at: "2027-03-28T19:30:00" }],
      lead_hours: 4,
    });
  });

  it("the reveal starter is a build-up then explainers, the second following on", () => {
    const [one, two] = STARTERS[2]!.parts.map((p) => toPart(p).part);
    expect([one!.story, two!.story]).toEqual(["build_up", "explainer"]);
    expect(two!.schedule.start_date).toBeUndefined();
    expect(two!.schedule).toMatchObject({
      kind: "every_n_days",
      every: 2,
      count: 7,
    });
  });

  it("says a saved series' days in plain words", () => {
    const s = (kind: Series["schedule_kind"], schedule: Record<string, unknown>, post_count = 8) =>
      ({ schedule_kind: kind, schedule, post_count }) as Series;
    expect(scheduleLabel(s("weekly", { weekdays: [4] }))).toBe("Fridays · 8 posts");
    expect(scheduleLabel(s("weekly", { weekdays: [0, 2, 4], every_weeks: 2 }))).toBe("Mondays, Wednesdays and Fridays, every 2 weeks · 8 posts");
    expect(scheduleLabel(s("events", { lead_hours: 3 }, 1))).toBe("3 hours before each event · 1 post");
    expect(scheduleLabel(s("every_n_days", { every_days: 2 }))).toBe("Every 2 days · 8 posts");
    // The 24-hour clock, as the Calendar shows the same posts.
    expect(wallClock("2027-03-28T15:30:00")).toBe("Sun, 28 Mar, 15:30");
    expect(wallClock("2027-03-28T00:05:00")).toBe("Sun, 28 Mar, 00:05");
    // A post in another year says its year (t2-1).
    expect(wallClock("2027-12-25T12:00:00", 2026)).toBe("Sat, 25 Dec 2027, 12:00");
    expect(wallClock("2027-12-25T12:00:00", 2027)).toBe("Sat, 25 Dec, 12:00");
    // The year is the business's, not the browser's: 14:00 UTC on 31 Dec is 1 Jan in Kiritimati.
    const lateDec = new Date("2026-12-31T14:00:00Z");
    expect(postWhen("2027-01-05T09:00:00", "Pacific/Kiritimati", lateDec)).toBe("Tue, 5 Jan, 09:00");
    expect(postWhen("2027-01-05T09:00:00", "America/New_York", lateDec)).toBe("Tue, 5 Jan 2027, 09:00");
  });

  it("counts a series' posts as they stand: cancelled ones are not posts (t2-5)", () => {
    const post = (status: string) => ({ status }) as Series["posts"][number];
    expect(postsLabel({ post_count: 8 })).toBe("8 posts");
    expect(postsLabel({ post_count: 3, posts: [post("planned"), post("cancelled"), post("planned")] })).toBe("2 posts, 1 cancelled");
    expect(postsLabel({ post_count: 1, posts: [post("planned")] })).toBe("1 post");
    expect(postsLabel({ post_count: 2, posts: [post("cancelled"), post("cancelled")] })).toBe("all 2 posts cancelled");
    const s = { schedule_kind: "weekly", schedule: { weekdays: [4] }, post_count: 8, posts: [post("planned"), post("cancelled")] } as unknown as Series;
    expect(scheduleLabel(s)).toBe("Fridays · 1 post, 1 cancelled");
  });

  it("puts a series on its campaign's tile as one sentence", () => {
    const s = (name: string, story: Series["story"], kind: Series["schedule_kind"], schedule: Record<string, unknown>) =>
      ({ name, story, schedule_kind: kind, schedule, post_count: 5 }) as Series;
    expect(seriesLine(s("Teasers", "build_up", "daily", {}))).toBe("Teasers: build up to a reveal, every day · 5 posts");
    // Named after its story: the story is not said twice.
    expect(seriesLine(s("Explainers", "explainer", "every_n_days", { every_days: 2 }))).toBe("Explainers: every 2 days · 5 posts");
    expect(seriesLine(s("Foodie Friday", "theme", "weekly", { weekdays: [4] }))).toMatch(/^Foodie Friday: .+, Fridays · 5 posts$/);
    // The days already say "before each event".
    expect(seriesLine(s("Match days", "before_events", "events", { lead_hours: 3 }))).toBe("Match days: 3 hours before each event · 5 posts");
  });

  it("says plainly what is wrong with a weekly series' numbers and days", () => {
    const weekly = (over: Partial<ReturnType<typeof blankPart>>) => toPart({ ...blankPart(), kind: "weekly", weekdays: [4], theme: "Food", ...over }).problems;
    expect(weekly({ every: "0", count: "8" })).toEqual(["Every how many weeks: a number from 1 to 60."]);
    expect(weekly({ every: "1", count: "0" })).toEqual(["How many posts: a number from 1 to 60."]);
    expect(weekly({ every: "1", start: "2027-03-10", end: "2027-03-01" })).toEqual(["The last day is before the first day."]);
  });
});

describe("the \"When the posts go out\" switcher (R1-13)", () => {
  it("has short words, so its five choices fit one row", () => {
    expect(SCHEDULES.map((s) => s.label)).toEqual(["Weekly", "Daily", "Every few days", "On dates", "Before events"]);
    expect(SCHEDULES.map((s) => s.label).join("").length).toBeLessThanOrEqual(50);
  });
});
