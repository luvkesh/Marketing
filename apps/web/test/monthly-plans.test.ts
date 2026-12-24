import { describe, expect, it } from "vitest";

import {
  approveLabel,
  attemptsLabel,
  monthChoices,
  monthLabel,
  monthRange,
  monthStart,
  nextMonth,
  type Plan,
  type PlanItem,
  planGatewayNote,
  validItems,
} from "@/lib/monthly-plans";

const item = (key: string, issues: PlanItem["issues"] = []): PlanItem =>
  ({ key, topic: key, day: "2027-02-05", time: "10:00", issues }) as PlanItem;

const reason = (code: string, message = "m") => ({ step: "s", code, message });

describe("monthly plans", () => {
  it("names months and reads the month picker", () => {
    expect(monthLabel("2027-02-01")).toBe("February 2027");
    expect(monthLabel("2027-12-15")).toBe("December 2027");
    expect(monthStart("2027-02")).toBe("2027-02-01");
    expect(monthStart(" 2027-02-14 ")).toBe("2027-02-01");
    for (const bad of ["", "2027-13", "2027-00", "Feb 2027", null, undefined]) expect(monthStart(bad)).toBeNull();
    expect(nextMonth("2027-12-15")).toBe("2028-01-01");
    expect(nextMonth("2027-01-31")).toBe("2027-02-01");
  });

  it("offers months from this one to two years ahead (bug sweep)", () => {
    expect(monthRange("2026-12-20")).toEqual({ min: "2026-12", max: "2028-12" });
  });

  it("lists the months to choose from, posting the same YYYY-MM as the month field (Safari has none)", () => {
    const months = monthChoices("2026-12-20");
    expect(months).toHaveLength(25);
    expect(months[0]).toEqual({ value: "2026-12", label: "December 2026" });
    expect(months[1]).toEqual({ value: "2027-01", label: "January 2027" });
    expect(months.at(-1)).toEqual({ value: "2028-12", label: "December 2028" });
    expect(new Set(months.map((m) => m.value)).size).toBe(25);
  });

  it("says why the Action Gateway decided as it did", () => {
    expect(planGatewayNote({ decision: null, reasons: [], autonomy_level: null })).toBe("");
    expect(planGatewayNote({ decision: "allow", reasons: [], autonomy_level: 5 })).toBe(
      "AI permissions level 5 lets the AI planner put a reviewed plan on the calendar.",
    );
    expect(planGatewayNote({ decision: "deny", reasons: [reason("x"), reason("advisory_only")], autonomy_level: 1 })).toBe(
      "The AI only advises here (AI permissions level 1), so a person decides.",
    );
    expect(planGatewayNote({ decision: "needs_approval", reasons: [reason("approval_required")], autonomy_level: 3 })).toBe(
      "At this AI permissions level a person approves a month's plan.",
    );
    expect(planGatewayNote({ decision: "deny", reasons: [reason("unheard_of", "Something else")], autonomy_level: 4 })).toBe(
      "Something else",
    );
  });

  it("approves only items without issues, and says how many", () => {
    const plan = { status: "proposed", items: [item("a"), item("b")] } as Pick<Plan, "status" | "items">;
    expect(approveLabel(plan)).toBe("Approve and add 2 entries");
    const escalated = {
      status: "escalated",
      items: [item("a"), item("b", [{ code: "outside_month", message: "not in February 2027" }])],
    } as Pick<Plan, "status" | "items">;
    expect(validItems(escalated).map((i) => i.key)).toEqual(["a"]);
    expect(approveLabel(escalated)).toBe("Add the 1 entry without issues");
  });

  it("counts the planner's drafts in words", () => {
    expect(attemptsLabel(0)).toBe("Not drafted yet");
    expect(attemptsLabel(1)).toBe("Drafted once");
    expect(attemptsLabel(2)).toBe("Drafted twice (the first draft broke the calendar's rules)");
  });
});
