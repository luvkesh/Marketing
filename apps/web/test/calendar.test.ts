import { describe, expect, it } from "vitest";

import { ROLE_PERMISSIONS } from "@/lib/roles";
import {
  actorLabel,
  addDays,
  anchorDay,
  bar,
  byDay,
  channelColour,
  channelsOf,
  onDay,
  shownInCell,
  calendarView,
  type Entry,
  ENTRY_MOVES,
  entryMoves,
  entryFields,
  fieldName,
  gatewayNote,
  monthGrid,
  period,
  placement,
  type Proposal,
  proposalAgent,
  proposedFields,
  type Revision,
  revisionSummary,
  todayIn,
  weekStart,
  when,
} from "@/lib/calendar";
import { visibleNav } from "@/lib/nav";

const entry = (over: Partial<Entry>): Entry =>
  ({ id: "e", topic: "t", planned_local: "2027-01-05T10:00:00", timezone: "Asia/Kolkata", channel: "instagram", format: "reel", ...over }) as Entry;

describe("calendar", () => {
  it("is in the navigation for every role, after Campaigns", () => {
    for (const role of ["owner", "viewer"]) {
      const segments = visibleNav(ROLE_PERMISSIONS[role]!).map((n) => n.segment);
      expect(segments.indexOf("calendar")).toBe(segments.indexOf("campaigns") + 1);
    }
  });

  it("works out the period each view shows", () => {
    // January 2027 starts on a Friday: the month grid starts on Monday 28 December.
    expect(period("month", "2027-01-15")).toEqual({
      start: "2026-12-28",
      end: "2027-01-31",
      label: "January 2027",
      previous: "2026-12-01",
      next: "2027-02-01",
      unit: "month",
    });
    expect(period("list", "2027-01-15")).toMatchObject({ start: "2027-01-01", end: "2027-01-31" });
    expect(period("week", "2027-01-07")).toMatchObject({
      start: "2027-01-04",
      end: "2027-01-10",
      label: "Week of 4 Jan 2027",
      previous: "2026-12-28",
      next: "2027-01-11",
    });
    expect(period("timeline", "2027-05-20")).toMatchObject({
      start: "2027-04-01",
      end: "2027-06-30",
      label: "April to June 2027",
      previous: "2027-01-01",
      next: "2027-07-01",
    });
    expect(weekStart("2027-01-10")).toBe("2027-01-04");
    expect(addDays("2027-02-28", 1)).toBe("2027-03-01");
  });

  it("lays a month out in whole weeks, Monday first", () => {
    const grid = monthGrid("2027-02-10");
    expect(grid[0]![0]).toBe("2027-02-01");
    expect(grid.at(-1)!.at(-1)).toBe("2027-02-28");
    expect(grid.every((w) => w.length === 7)).toBe(true);
  });

  it("reads the date and view from the query safely", () => {
    expect(anchorDay("2027-03-04", "2026-12-14")).toBe("2027-03-04");
    expect(anchorDay("not-a-date", "2026-12-14")).toBe("2026-12-14");
    expect(anchorDay(undefined, "2026-12-14")).toBe("2026-12-14");
    expect(calendarView("kanban")).toBe("kanban");
    expect(calendarView("gantt")).toBe("month");
    // 20:00 UTC on 14 December is already 15 December in India.
    expect(todayIn("Asia/Kolkata", new Date("2026-12-14T20:00:00Z"))).toBe("2026-12-15");
    expect(todayIn("Not/AZone", new Date("2026-12-14T20:00:00Z"))).toBe("2026-12-14");
  });

  it("groups entries by their local day and says when and where", () => {
    const map = byDay([entry({ id: "a" }), entry({ id: "b", planned_local: "2027-01-05T23:30:00" }), entry({ id: "c", planned_local: "2027-01-06T00:30:00" })]);
    expect([...map].map(([d, list]) => [d, list.map((e) => e.id)])).toEqual([
      ["2027-01-05", ["a", "b"]],
      ["2027-01-06", ["c"]],
    ]);
    expect(when(entry({}))).toBe("Tue, 5 Jan 2027, 10:00 (Kolkata time)");
    expect(placement({ channel: "youtube", format: "short" })).toBe("YouTube short");
    expect(placement({ channel: "email", format: "campaign_email" })).toBe("Campaign email");
  });

  it("places campaigns on the timeline", () => {
    expect(bar("2027-04-01", "2027-06-30", "2027-04-01", "2027-06-30")).toEqual({ left: 0, width: 100 });
    const half = bar("2027-05-16", null, "2027-04-01", "2027-06-29");
    expect(half?.left).toBeCloseTo(50, 0);
    expect(half?.width).toBeCloseTo(50, 0);
    expect(bar("2027-01-01", "2027-03-31", "2027-04-01", "2027-06-30")).toBeNull();
    expect(bar("2027-01-01", "2027-12-31", "2027-04-01", "2027-06-30")).toEqual({ left: 0, width: 100 });
  });

  it("reads the plan form", () => {
    const form = new FormData();
    form.set("topic", " Monsoon guide ");
    form.set("placement", "instagram/carousel");
    form.set("date", "2027-01-05");
    form.set("time", "18:30");
    form.set("objective_id", "o1");
    form.set("kpi_key", "roas");
    form.set("campaign_id", "");
    form.set("pillar_key", "destinations");
    expect(entryFields(form)).toEqual({
      topic: "Monsoon guide",
      brief: null,
      objective_id: "o1",
      kpi_key: "roas",
      campaign_id: null,
      pillar_key: "destinations",
      audience_segment_id: null,
      opportunity_id: null,
      channel: "instagram",
      format: "carousel",
      planned_local: "2027-01-05T18:30:00",
    });
  });

  it("offers the moves the API allows and describes revisions", () => {
    expect(ENTRY_MOVES.planned.map((m) => m.to)).toEqual(["in_production", "idea", "cancelled"]);
    expect(ENTRY_MOVES.cancelled.map((m) => m.to)).toEqual(["idea"]);
    // In production and Ready follow the work: no button only flips to them, and once work
    // exists only cancelling is left.
    expect(entryMoves("planned", false).map((m) => m.to)).toEqual(["idea", "cancelled"]);
    expect(entryMoves("in_production", false).map((m) => m.to)).toEqual(["planned", "cancelled"]);
    expect(entryMoves("planned", true).map((m) => m.to)).toEqual(["cancelled"]);
    expect(entryMoves("ready", true).map((m) => m.to)).toEqual(["cancelled"]);
    expect(entryMoves("cancelled", true).map((m) => m.to)).toEqual(["idea"]);
    const rev = (over: Partial<Revision>): Revision =>
      ({ change: "edited", changed_fields: [], before: {}, after: {}, ...over }) as Revision;
    expect(revisionSummary(rev({ change: "created", before: null, after: { status: "idea" } }))).toBe("Added as an idea");
    expect(revisionSummary(rev({ change: "created", before: null, after: { status: "planned" } }))).toBe("Planned");
    expect(revisionSummary(rev({ change: "status", before: { status: "planned" }, after: { status: "in_production" } }))).toBe(
      "Moved from Planned to In production",
    );
    expect(revisionSummary(rev({ changed_fields: ["planned_at"] }))).toBe("Changed time");
    expect(revisionSummary(rev({ changed_fields: ["pillar_key", "planned_at", "strategy_id", "topic"] }))).toBe(
      "Changed theme, time and topic",
    );
  });

  it("describes agents' proposals and who made a change", () => {
    const proposal = (over: Partial<Proposal>): Proposal =>
      ({ kind: "edit", changes: {}, target_status: null, decision: "deny", reasons: [], autonomy_level: 1, ...over }) as Proposal;
    expect(proposalAgent("d7.content_strategist@1")).toBe("Content strategist (version 1)");
    expect(proposalAgent("cmo.planner@2")).toBe("CMO planner (version 2)");
    expect(
      proposedFields(proposal({ changes: { kpi_key: "ctr", topic: "Munnar", planned_local: "2027-01-02T09:00:00" } })),
    ).toEqual([
      ["topic", "Munnar"],
      ["planned_local", "2027-01-02T09:00:00"],
      ["kpi_key", "ctr"],
    ]);
    expect(proposedFields(proposal({ kind: "status", changes: null, target_status: "ready" }))).toEqual([["status", "ready"]]);
    expect([fieldName("planned_local"), fieldName("kpi_key"), fieldName("audience_segment_id")]).toEqual([
      "Time",
      "Number to track",
      "Customer group",
    ]);
    const reason = (code: string) => [{ step: "autonomy", code, message: `raw ${code}` }];
    expect(gatewayNote(proposal({ reasons: reason("advisory_only") }))).toMatch(/only advise/);
    expect(gatewayNote(proposal({ decision: "needs_approval", reasons: reason("not_routine") }))).toMatch(/within 48 hours/);
    expect(gatewayNote(proposal({ reasons: reason("something_new") }))).toBe("raw something_new");
    expect(gatewayNote(proposal({ decision: "allow", autonomy_level: 5 }))).toBe(
      "More than 48 hours ahead at AI permissions level 5, so the AI could make it.",
    );
    const rev = (over: Partial<Revision>): Revision => ({ actor_type: "user", proposal_id: null, ...over }) as Revision;
    expect(actorLabel(rev({}))).toBe("a person");
    expect(actorLabel(rev({ proposal_id: "p" }))).toBe("a person, accepting the AI's suggestion");
    expect(actorLabel(rev({ actor_type: "agent", proposal_id: "p" }))).toBe("the AI, on its own");
    // With the team list, the person is named.
    const named = (id: string) => (id === "u1" ? "Asha Rao" : undefined);
    expect(actorLabel(rev({ user_id: "u1" }), named)).toBe("Asha Rao");
    expect(actorLabel(rev({ user_id: "u1", proposal_id: "p" }), named)).toBe("Asha Rao, accepting the AI's suggestion");
    expect(actorLabel(rev({ user_id: "u2" }), named)).toBe("a person");
  });

  it("gives each channel a colour, fits a day into its cell and moves an entry to another day", () => {
    expect(channelColour("instagram")).toBe("instagram");
    expect(channelColour("pinterest")).toBe("other");
    expect(channelsOf([{ channel: "youtube" }, { channel: "email" }, { channel: "youtube" }, { channel: "x" }])).toEqual([
      "email",
      "x",
      "youtube",
    ]);
    // Three fit; a fourth leaves room for the "2 more" line.
    expect([0, 1, 3, 4, 9].map((n) => shownInCell(n))).toEqual([0, 1, 3, 2, 2]);
    expect(onDay({ planned_local: "2027-01-05T18:30:00" }, "2027-01-08")).toBe("2027-01-08T18:30:00");
  });
});
