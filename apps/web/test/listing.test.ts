import { describe, expect, it } from "vitest";

import { ART } from "@/lib/art";
import {
  TILES,
  checkText,
  dayTimes,
  kindLabel,
  listingStatus,
  tileState,
  updateLine,
  buttonLinkProblem,
  hoursSpan,
  offerLinkProblem,
  weekLines,
  weekPeriods,
} from "@/lib/listing";

const WEEK = {
  periods: [
    { day: "MONDAY", open: "10:00", close: "14:00" },
    { day: "MONDAY", open: "16:00", close: "20:00" },
    { day: "SATURDAY", open: "10:00", close: "24:00" },
  ],
};

describe("listing", () => {
  it("writes the week Monday first, with closed days", () => {
    const lines = weekLines(WEEK);
    expect(lines).toHaveLength(7);
    expect(lines[0]).toBe("Monday: 10:00 to 14:00, 16:00 to 20:00");
    expect(lines[1]).toBe("Tuesday: closed");
    expect(lines[5]).toBe("Saturday: 10:00 to 24:00");
    expect(dayTimes(WEEK, "MONDAY")).toEqual({ open: "10:00", close: "14:00" });
    expect(dayTimes(undefined, "MONDAY")).toEqual({ open: "", close: "" });
  });

  it("names kinds and statuses in plain words", () => {
    expect(kindLabel("special_hours")).toBe("Special day");
    expect(listingStatus("live")).toEqual({
      label: "Live on Google",
      tone: "success",
    });
    expect(listingStatus("failed").label).toBe("Not done");
    expect(listingStatus("other").label).toBe("other");
  });

  it("says what a change is in one line", () => {
    expect(
      updateLine({
        kind: "offer",
        content: { title: "Monsoon sale" },
        starts_on: "2027-01-05",
        ends_on: "2027-01-05",
      }),
    ).toContain("Monsoon sale (");
    expect(
      updateLine({
        kind: "special_hours",
        content: { closed: true, name: "Holi" },
        starts_on: "2027-03-22",
      }),
    ).toMatch(/^Holi, .*: closed$/);
    expect(
      updateLine({
        kind: "special_hours",
        content: { closed: false, open: "10:00", close: "13:00" },
        starts_on: "2027-03-22",
      }),
    ).toMatch(/: 10:00 to 13:00$/);
    expect(
      updateLine({ kind: "photo", content: { category: "EXTERIOR" } }),
    ).toBe("Outside photo");
    expect(updateLine({ kind: "hours", content: WEEK })).toBe(
      "Monday: 10:00 to 14:00, 16:00 to 20:00; Saturday: 10:00 to 24:00",
    );
  });

  it("turns each check into words and the form that settles it", () => {
    expect(
      checkText({ key: "nothing_posted", fix: "offer", facts: {} }).body,
    ).toContain("yet");
    expect(
      checkText({
        key: "nothing_posted",
        fix: "offer",
        facts: { days_since: 9 },
      }).body,
    ).toContain("9 days ago");
    const special = checkText({
      key: "special_day",
      fix: "special_hours",
      facts: { name: "Diwali", day: "2027-10-29" },
    });
    expect(special.title).toBe("Diwali is coming");
    expect(special.form).toBe("special");
    expect(
      checkText({
        key: "offer_ending",
        fix: "offer",
        facts: { title: "Sale", ends_on: "2027-01-05" },
      }).body,
    ).toContain('"Sale" ends on');
    expect(
      checkText({
        key: "no_new_photo",
        fix: "photo",
        facts: { days_since: 40 },
      }).body,
    ).toContain("40 days ago");
  });

  it("has a tile with a picture for every form a check can point to", () => {
    expect(TILES.map((t) => t.key)).toEqual([
      "offer",
      "update",
      "hours",
      "special",
      "photo",
    ]);
    for (const t of TILES) expect(ART).toContain(t.art);
    for (const key of [
      "nothing_posted",
      "offer_ending",
      "special_day",
      "no_new_photo",
    ]) {
      const form = checkText({ key, fix: "", facts: {} }).form;
      expect(TILES.some((t) => t.key === form)).toBe(true);
    }
  });

  it("says in a few words what each tile holds", () => {
    const empty = {
      running_offers: [],
      last_post: null,
      hours: null,
      special_days: [],
      last_photo: null,
    };
    expect(TILES.map((t) => tileState(t.key, empty))).toEqual([
      "None running",
      "Share some news",
      "Not set from here",
      "None ahead",
      "None yet",
    ]);
    const set = {
      running_offers: [
        {
          kind: "offer",
          content: { title: "Monsoon sale" },
          starts_on: "2027-01-01",
          ends_on: "2027-01-08",
        },
      ],
      last_post: { kind: "update", content: { summary: "New rooms open" } },
      hours: { kind: "hours", content: WEEK },
      special_days: [],
      last_photo: { kind: "photo", content: { category: "EXTERIOR" } },
    };
    expect(tileState("offer", set)).toMatch(/^Monsoon sale until /);
    expect(tileState("update", set)).toBe("New rooms open");
    expect(tileState("hours", set)).toBe("Open 2 days a week");
    expect(tileState("photo", set)).toMatch(/^Last: /);
  });
});

describe("an offer's link", () => {
  it("is checked for https:// before it is sent", () => {
    expect(offerLinkProblem("")).toBeNull();
    expect(offerLinkProblem("https://hillstays.example/offer")).toBeNull();
    expect(offerLinkProblem("http://not-https.example")).toBe("The link to use the offer must start with https://.");
    expect(offerLinkProblem("hillstays.example")).not.toBeNull();
    // t3-12: an update's button link says what is wrong, in the form's words.
    expect(buttonLinkProblem("")).toBeNull();
    expect(buttonLinkProblem("https://pinkcity.example/book")).toBeNull();
    expect(buttonLinkProblem("http://pinkcity.example/book")).toBe(
      "The button link must start with https://, such as https://example.com/book.",
    );
    // t3-13: hours past midnight end the next day.
    expect(hoursSpan("18:00", "01:00")).toBe("18:00 to 01:00 the next day");
    expect(hoursSpan("10:00", "24:00")).toBe("10:00 to 24:00");
    expect(hoursSpan("10:00", "19:00")).toBe("10:00 to 19:00");
  });
});

describe("the week typed in the hours form", () => {
  const form = (values: Record<string, string>) => (name: string) => values[name] ?? "";

  it("skips a day ticked Closed, even with times left in its hidden fields", () => {
    const week = weekPeriods(
      form({ open_MONDAY: "09:00", close_MONDAY: "00:00", closed_SUNDAY: "on", open_SUNDAY: "12:30", close_SUNDAY: "12:30" }),
    );
    expect(week).toEqual({ periods: [{ day: "MONDAY", open: "09:00", close: "24:00" }] });
  });

  it("asks for the other time of a half-filled day, by its name", () => {
    expect(weekPeriods(form({ open_TUESDAY: "09:00" }))).toEqual({
      error: "Give both an opening and a closing time on Tuesday, or tick Closed.",
    });
  });

  it("needs one open day", () => {
    expect(weekPeriods(form({ closed_MONDAY: "on" }))).toEqual({ error: "Give the hours of at least one day." });
  });
});
