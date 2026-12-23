import { describe, expect, it } from "vitest";

import { costQuery, formatNanos, groupCaption, keyLabel, monthToDate, nanosToDecimal, share } from "@/lib/costs";

const today = new Date("2026-12-13T15:00:00Z");
const names = (id: string) => ({ "b-1": "Main" })[id];

describe("cost helpers", () => {
  it("formats nanos exactly, up to four decimals, and never shows a cost as zero", () => {
    expect(nanosToDecimal(12_345_678)).toBe("0.012345678");
    expect(nanosToDecimal(25_000_000_000)).toBe("25");
    expect(nanosToDecimal(0)).toBe("0");
    expect(formatNanos(12_345_678, "USD")).toBe("$0.0123");
    expect(formatNanos(1_234_567_890_123, "USD")).toBe("$1,234.5679");
    expect(formatNanos(25_000_000_000, "USD")).toBe("$25.00");
    expect(formatNanos(0, "USD")).toBe("$0.00");
    expect(formatNanos(49_999, "USD")).toBe("< $0.0001");
    expect(formatNanos(50_000, "USD")).toBe("$0.0001");
  });

  it("works out shares with integers", () => {
    expect(share(1, 3)).toBe("33.3%");
    expect(share(2, 3)).toBe("66.7%");
    expect(share(5, 5)).toBe("100.0%");
    expect(share(0, 0)).toBe("–");
  });

  it("names unattributed lines for what they are", () => {
    expect(keyLabel("department", null, names)).toBe("No department (not run by the AI team)");
    expect(keyLabel("brand", null, names)).toBe("Organization-wide");
    expect(keyLabel("brand", "b-1", names)).toBe("Main");
    expect(keyLabel("brand", "b-2", names)).toBe("b-2");
    expect(keyLabel("department", "paid_media", names)).toBe("Paid ads");
    expect(keyLabel("requester", "agent", names)).toBe("The AI team");
    expect(keyLabel("agent", "d10.data_analyst@1", names)).toBe("Data analyst (version 1)");
    expect(keyLabel("department", "website_seo", names)).toBe("Website and search");
    expect(keyLabel("task_type", "seo_audit", names)).toBe("SEO audit");
    expect(keyLabel("workflow", "weekly_review", names)).toBe("Weekly review");
    expect(keyLabel("model", "fake/fake-echo", names)).toBe("fake-echo (test stand-in)");
    expect(keyLabel("model", "anthropic/claude-sonnet-4", names)).toBe("claude-sonnet-4 (Anthropic)");
    expect(keyLabel("model", "local-model", names)).toBe("local-model");
    expect(keyLabel("day", "2026-12-22", names)).toBe("22 Dec 2026");
  });

  it("heads the table in plain words and keeps capitals where they belong", () => {
    expect(groupCaption("department")).toBe("Costs by department");
    expect(groupCaption("agent")).toBe("Costs by AI team member");
    expect(groupCaption("model")).toBe("Costs by AI model");
    expect(groupCaption("day")).toBe("Costs by day (UTC)");
  });

  it("reads the period and falls back to this month when it cannot be used", () => {
    expect(monthToDate(today)).toEqual({ start: "2026-12-01", end: "2026-12-13" });
    expect(costQuery({}, today)).toEqual({
      start: "2026-12-01",
      end: "2026-12-13",
      groupBy: "department",
      scope: "brand",
      problem: null,
    });
    expect(costQuery({ start: "2026-11-01", end: "2026-11-30", group_by: "agent", scope: "organization" }, today)).toEqual({
      start: "2026-11-01",
      end: "2026-11-30",
      groupBy: "agent",
      scope: "organization",
      problem: null,
    });
    expect(costQuery({ group_by: "colour" }, today).groupBy).toBe("department");
    expect(costQuery({ start: "2026-12-02", end: "2026-12-01" }, today).problem).toMatch(/^The period must end/);
    expect(costQuery({ start: "2026-02-30", end: "2026-03-01" }, today).problem).toMatch(/^Enter both dates/);
    expect(costQuery({ start: "2025-01-01", end: "2026-01-02" }, today).problem).toMatch(/at most 366 days/);
    expect(costQuery({ start: "2025-01-01", end: "2026-01-01" }, today).problem).toBeNull();
    // Bug t6-3: a far-away day is a message next to the dates, not a crash.
    expect(costQuery({ start: "9999-12-31", end: "9999-12-31" }, today).problem).toBe("Choose dates up to today. Showing this month instead.");
    expect(costQuery({ start: "1000-01-01", end: "1000-01-02" }, today).problem).toMatch(/^Choose dates from 2000 on/);
  });
});
