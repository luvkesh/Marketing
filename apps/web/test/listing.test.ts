import { describe, expect, it } from "vitest";

import { checkText, dayTimes, kindLabel, listingStatus, updateLine, weekLines } from "@/lib/listing";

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
    expect(listingStatus("live")).toEqual({ label: "Live on Google", tone: "success" });
    expect(listingStatus("failed").label).toBe("Not done");
    expect(listingStatus("other").label).toBe("other");
  });

  it("says what a change is in one line", () => {
    expect(
      updateLine({ kind: "offer", content: { title: "Monsoon sale" }, starts_on: "2027-01-05", ends_on: "2027-01-05" }),
    ).toContain("Monsoon sale (");
    expect(updateLine({ kind: "special_hours", content: { closed: true, name: "Holi" }, starts_on: "2027-03-22" })).toMatch(
      /^Holi, .*: closed$/,
    );
    expect(updateLine({ kind: "special_hours", content: { closed: false, open: "10:00", close: "13:00" }, starts_on: "2027-03-22" })).toMatch(
      /: 10:00 to 13:00$/,
    );
    expect(updateLine({ kind: "photo", content: { category: "EXTERIOR" } })).toBe("Outside photo");
    expect(updateLine({ kind: "hours", content: WEEK })).toBe("Monday: 10:00 to 14:00, 16:00 to 20:00; Saturday: 10:00 to 24:00");
  });

  it("turns each check into words and the form that settles it", () => {
    expect(checkText({ key: "nothing_posted", fix: "offer", facts: {} }).body).toContain("yet");
    expect(checkText({ key: "nothing_posted", fix: "offer", facts: { days_since: 9 } }).body).toContain("9 days ago");
    const special = checkText({ key: "special_day", fix: "special_hours", facts: { name: "Diwali", day: "2027-10-29" } });
    expect(special.title).toBe("Diwali is coming");
    expect(special.form).toBe("special");
    expect(checkText({ key: "offer_ending", fix: "offer", facts: { title: "Sale", ends_on: "2027-01-05" } }).body).toContain('"Sale" ends on');
    expect(checkText({ key: "no_new_photo", fix: "photo", facts: { days_since: 40 } }).body).toContain("40 days ago");
  });
});
