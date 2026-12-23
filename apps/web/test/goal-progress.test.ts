import { describe, expect, it } from "vitest";

import { lastFullMonth, monthForGoal, progress } from "@/lib/goal-progress";

describe("lastFullMonth", () => {
  it("is the whole month before today", () => {
    expect(lastFullMonth("2026-12-19")).toEqual({ start: "2026-11-01", end: "2026-11-30", label: "November 2026" });
  });
  it("crosses the year", () => {
    expect(lastFullMonth("2027-01-03")).toEqual({ start: "2026-12-01", end: "2026-12-31", label: "December 2026" });
  });
});

describe("progress", () => {
  it("places a rising number between its starting point and target", () => {
    expect(progress("100", "200", "150")).toMatchObject({ percent: 50, state: "on_the_way" });
  });
  it("works for a number that should fall", () => {
    expect(progress("1000", "900", "975")).toMatchObject({ percent: 25, state: "on_the_way" });
  });
  it("says when the target is reached or passed", () => {
    expect(progress("1000", "900", "850")).toMatchObject({ percent: 100, state: "reached" });
  });
  it("says when the number moves the wrong way", () => {
    expect(progress("100", "200", "80")).toMatchObject({ percent: 0, state: "wrong_way" });
  });
  it("gives nothing when a number is missing: missing is never zero", () => {
    expect(progress(null, "200", "150")).toBeNull();
    expect(progress("100", "200", null)).toBeNull();
    expect(progress("100", "100", "100")).toBeNull();
  });
});

describe("monthForGoal", () => {
  const today = "2026-12-22";
  const november = lastFullMonth(today);
  it("is the last whole month for a goal running now", () => {
    expect(monthForGoal(november, "2026-01-01", "2027-06-30", today)).toMatchObject({ start: "2026-11-01", last: false, before: false });
  });
  it("is none for a goal that has not started (bug sweep T1-09)", () => {
    expect(monthForGoal(november, "2027-01-01", "2027-12-31", today)).toBeNull();
  });
  it("says when the month came before a goal that started this month", () => {
    expect(monthForGoal(november, "2026-12-22", "2027-12-21", today)).toMatchObject({ start: "2026-11-01", before: true });
  });
  it("is the goal's own last whole month once it has ended", () => {
    expect(monthForGoal(november, "2020-01-01", "2020-12-31", today)).toMatchObject({ start: "2020-12-01", end: "2020-12-31", last: true });
    expect(monthForGoal(november, "2020-01-01", "2020-12-15", today)).toMatchObject({ start: "2020-11-01", last: true });
  });
});
