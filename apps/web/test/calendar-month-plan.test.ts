import { describe, expect, it } from "vitest";

import { dayTile, issueLines, issueSentence } from "@/lib/calendar-month-plan";
import { PLAN_STATUS, planCardLine, planName, type Plan } from "@/lib/monthly-plans";

describe("a month plan's posts", () => {
  it("lists each broken rule as its own sentence", () => {
    expect(
      issueLines([
        { message: "1 Jan 2026 is not in January 2027." },
        { message: "1 Jan 2026 at 09:30 has already passed." },
        { message: "this channel is not one the app can plan posts for" },
      ]),
    ).toEqual([
      "1 Jan 2026 is not in January 2027.",
      "1 Jan 2026 at 09:30 has already passed.",
      "This channel is not one the app can plan posts for.",
    ]);
    expect(issueSentence("  ")).toBe("");
  });

  it("gives a day outside the plan's month its month and year", () => {
    expect(dayTile("2027-01-05", "2027-01-01")).toEqual({ number: 5, under: "Tue", outside: false });
    expect(dayTile("2026-01-01", "2027-01-01")).toEqual({ number: 1, under: "Jan 2026", outside: true });
  });
});

describe("monthly plans in lists", () => {
  const plan = (over: Partial<Plan>) => ({ month: "2027-01-01", created_at: "2026-12-22T10:00:00Z", entries_wanted: 12, attempts: 2, items: [], ...over }) as Plan;

  it("counts in the singular when there is one", () => {
    const one = plan({ entries_wanted: 1, items: [{ issues: [{ code: "x", message: "y" }] }] as unknown as Plan["items"] });
    expect(planCardLine(one)).toBe("1 entry wanted · Drafted twice (the first draft broke the calendar's rules) · 1 item, 0 without issues");
  });

  it("tells two plans of the same month apart", () => {
    const a = plan({});
    const b = plan({ created_at: "2026-12-20T10:00:00Z" });
    expect(planName(a)).toBe("Plan for January 2027");
    expect(planName(b, [a, b])).toBe("Plan for January 2027, asked 20 Dec");
  });

  it("calls a failed plan what a failed month plan is called", () => {
    expect(PLAN_STATUS.failed.label).toBe("Did not work");
  });
});
