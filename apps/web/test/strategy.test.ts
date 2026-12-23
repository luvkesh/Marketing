import { describe, expect, it } from "vitest";

import { ROLE_PERMISSIONS } from "@/lib/roles";
import {
  campaignFields,
  campaignPage,
  campaignPageOf,
  campaignsHref,
  campaignView,
  CAMPAIGN_MOVES,
  indent,
  parentLabel,
  selfAndBelow,
  type Campaign,
} from "@/lib/campaigns";
import { visibleNav } from "@/lib/nav";
import { dateRange, dayLabel } from "@/lib/periods";
import { byPeriod, diff, lineDiff, overlaps, pillarKey, pillarsFrom, pillarsFromRows, pillarsText, type Strategy, unchanged } from "@/lib/strategy";

const version = (over: Partial<Strategy>): Strategy => ({
  id: "s1",
  period_start: "2027-01-01",
  period_end: "2027-03-31",
  version: 1,
  title: "Q1 plan",
  summary: "Lead with monsoon planning.\nPublish twice a week.",
  pillars: [
    { key: "destinations", name: "Destinations", mix_target_pct: 60, description: null },
    { key: "travel_tips", name: "Travel tips", mix_target_pct: 40, description: null },
  ],
  objective_ids: ["o1"],
  status: "approved",
  data_realm: "live",
  based_on_id: null,
  created_by_type: "user",
  created_by_id: null,
  created_at: "2026-12-14T05:00:00Z",
  updated_at: "2026-12-14T05:00:00Z",
  submitted_at: null,
  submitted_by_id: null,
  review_note: null,
  approved_at: null,
  self_approved: false,
  you_may_self_approve: false,
  approved_by_id: null,
  superseded_at: null,
  superseded_by_id: null,
  ...over,
});

describe("strategy", () => {
  it("puts Strategy and Campaigns in the navigation for every role, after Opportunities", () => {
    for (const role of ["owner", "viewer"]) {
      const segments = visibleNav(ROLE_PERMISSIONS[role]!).map((n) => n.segment);
      const at = segments.indexOf("opportunities");
      expect(segments.slice(at, at + 3)).toEqual(["opportunities", "strategy", "campaigns"]);
    }
  });

  it("reads pillars typed one per line, and writes them back", () => {
    const typed = "Destinations | 60\nTravel tips | 40% | How to plan | and pack\n\n";
    const parsed = pillarsFrom(typed);
    expect(parsed).toEqual({
      pillars: [
        { key: "destinations", name: "Destinations", mix_target_pct: 60, description: null },
        { key: "travel_tips", name: "Travel tips", mix_target_pct: 40, description: "How to plan | and pack" },
      ],
    });
    if ("pillars" in parsed) expect(pillarsText(parsed.pillars)).toBe("Destinations | 60\nTravel tips | 40 | How to plan | and pack");
    expect(pillarsFrom("Deals")).toEqual({ pillars: [{ key: "deals", name: "Deals", mix_target_pct: null, description: null }] });
    expect(pillarsFrom("Deals | lots")).toEqual({ error: "Line 1: the share is a whole percent, for example 40." });
    expect(pillarsFrom(" | 40")).toEqual({ error: "Line 1: give the theme a name." });
    expect(pillarsFrom(Array.from({ length: 9 }, (_, i) => `P${i}`).join("\n"))).toEqual({ error: "At most 8 main themes." });
  });

  it("makes pillar keys the API accepts", () => {
    expect(pillarKey("Food & Culture")).toBe("food_culture");
    expect(pillarKey("Café guides")).toBe("cafe_guides");
    expect(pillarKey("2027 launches")).toBe("p_2027_launches");
    expect(pillarKey("x".repeat(60))).toHaveLength(40);
  });

  it("gives themes in any script, or differing only in punctuation, their own keys (bug sweep)", () => {
    const hindi = pillarsFrom("यात्रा | 50\nसुझाव | 50");
    expect("pillars" in hindi).toBe(true);
    if (!("pillars" in hindi)) return;
    const [a, b] = hindi.pillars.map((p) => p.key);
    expect(a).toMatch(/^p_[a-z0-9]+$/);
    expect(b).toMatch(/^p_[a-z0-9]+$/);
    expect(a).not.toBe(b);
    expect(pillarKey("यात्रा")).toBe(a);
    const marks = pillarsFrom("Trips! | 50\nTrips? | 50");
    expect("pillars" in marks && marks.pillars.map((p) => p.key)).toEqual(["trips", "trips_2"]);
  });

  it("refuses a share over 100 and a name over 100 characters before asking the API", () => {
    expect(pillarsFrom("Deals | 120")).toEqual({ error: "Line 1: the share is at most 100%." });
    expect(pillarsFrom(`${"x".repeat(101)} | 50`)).toEqual({
      error: "Line 1: a theme's name can be at most 100 characters long.",
    });
  });

  it("groups versions by period in the API's order", () => {
    const groups = byPeriod([
      version({ id: "b", version: 2 }),
      version({ id: "a", version: 1 }),
      version({ id: "y", period_end: "2027-12-31" }),
    ]);
    expect(groups.map((g) => [g.end, g.versions.map((v) => v.id)])).toEqual([
      ["2027-03-31", ["b", "a"]],
      ["2027-12-31", ["y"]],
    ]);
  });

  it("diffs lines", () => {
    expect(lineDiff("a\nb\nc", "a\nc\nd")).toEqual([
      { kind: "same", text: "a" },
      { kind: "removed", text: "b" },
      { kind: "same", text: "c" },
      { kind: "added", text: "d" },
    ]);
    expect(lineDiff("same", "same")).toEqual([{ kind: "same", text: "same" }]);
  });

  it("shows what changed between versions", () => {
    const before = version({});
    const after = version({
      id: "s2",
      version: 2,
      title: "Q1 plan, revised",
      summary: "Lead with monsoon planning.\nPublish three times a week.",
      pillars: [
        { key: "destinations", name: "Destinations", mix_target_pct: 50, description: null },
        { key: "deals", name: "Deals", mix_target_pct: 50, description: null },
      ],
      objective_ids: ["o2"],
    });
    const d = diff(before, after);
    expect(d.title).toEqual({ before: "Q1 plan", after: "Q1 plan, revised" });
    expect(d.summary?.filter((l) => l.kind !== "same").map((l) => `${l.kind}:${l.text}`)).toEqual([
      "removed:Publish twice a week.",
      "added:Publish three times a week.",
    ]);
    expect(d.pillars.added.map((p) => p.key)).toEqual(["deals"]);
    expect(d.pillars.removed.map((p) => p.key)).toEqual(["travel_tips"]);
    expect(d.pillars.changed.map((c) => [c.before.mix_target_pct, c.after.mix_target_pct])).toEqual([[60, 50]]);
    expect(d.objectives).toEqual({ added: ["o2"], removed: ["o1"] });
    expect(unchanged(d)).toBe(false);
    expect(unchanged(diff(before, version({ id: "s3", version: 3 })))).toBe(true);
  });

  it("writes dates in words", () => {
    expect(dayLabel("2027-01-01")).toBe("1 Jan 2027");
    expect(dateRange("2027-01-01", "2027-03-31")).toBe("1 Jan 2027 to 31 Mar 2027");
    expect(dateRange("2027-06-01", null)).toBe("From 1 Jun 2027, open-ended");
  });
});

describe("campaigns", () => {
  it("reads the form, sending empty optional fields as null", () => {
    const form = new FormData();
    form.set("name", "  Monsoon getaways ");
    form.set("campaign_type", "seasonal");
    form.set("description", "");
    form.set("start_date", "2027-06-01");
    form.set("end_date", "");
    form.set("parent_id", "");
    form.append("objective", "o1");
    form.append("objective", "o1");
    form.append("kpi", "roas");
    form.set("strategy_id", "");
    expect(campaignFields(form)).toEqual({
      name: "Monsoon getaways",
      campaign_type: "seasonal",
      description: null,
      start_date: "2027-06-01",
      end_date: null,
      parent_id: null,
      objective_ids: ["o1"],
      kpi_keys: ["roas"],
      strategy_id: null,
    });
  });

  it("offers only the moves the API allows, asking why for hold and cancel", () => {
    expect(CAMPAIGN_MOVES.planned.map((m) => m.to)).toEqual(["active", "cancelled"]);
    expect(CAMPAIGN_MOVES.active.filter((m) => m.reason).map((m) => m.to)).toEqual(["on_hold", "cancelled"]);
    expect(CAMPAIGN_MOVES.completed).toEqual([]);
    expect(CAMPAIGN_MOVES.cancelled).toEqual([]);
  });

  it("shows the tree", () => {
    expect(parentLabel({ name: "Kerala flight", depth: 2 } as Campaign)).toBe("— — Kerala flight");
    // A select cannot wrap: a very long name is cut.
    const long = parentLabel({ name: "X".repeat(200), depth: 0 } as Campaign);
    expect(long).toHaveLength(80);
    expect(long.endsWith("…")).toBe(true);
    expect([0, 1, 3, 7].map(indent)).toEqual(["", "ml-6", "ml-18", "ml-18"]);
    // A campaign cannot go under itself or any campaign below it.
    const tree = [
      { id: "a", parent_id: null },
      { id: "b", parent_id: "a" },
      { id: "c", parent_id: "b" },
      { id: "d", parent_id: null },
    ];
    expect([...selfAndBelow("a", tree)].sort()).toEqual(["a", "b", "c"]);
    expect([...selfAndBelow("d", tree)]).toEqual(["d"]);
    expect(campaignView("finished")).toBe("finished");
    expect(campaignView("nonsense")).toBe("running");
    expect(campaignView(undefined)).toBe("running");
  });
});

describe("themes as rows (bug sweep T1-17)", () => {
  it("reads rows, skips empty ones and names a bad row by its number", () => {
    expect(
      pillarsFromRows([
        { name: "Destinations", share: "60", description: "" },
        { name: "", share: "", description: "" },
        { name: "Travel tips", share: "40%", description: "How to plan" },
      ]),
    ).toEqual({
      pillars: [
        { key: "destinations", name: "Destinations", mix_target_pct: 60, description: null },
        { key: "travel_tips", name: "Travel tips", mix_target_pct: 40, description: "How to plan" },
      ],
    });
    expect(pillarsFromRows([{ name: "", share: "40", description: "" }])).toEqual({ error: "Theme 1: give the theme a name." });
    expect(pillarsFromRows([{ name: "Deals", share: "lots", description: "" }])).toEqual({
      error: "Theme 1: the share is a whole percent, for example 40.",
    });
  });
});

describe("overlaps (bug sweep T1-17, T1-18)", () => {
  it("is true when two periods share a day", () => {
    expect(overlaps({ start: "2027-01-01", end: "2027-03-31" }, { start: "2027-02-01", end: "2027-04-30" })).toBe(true);
    expect(overlaps({ start: "2027-01-01", end: "2027-03-31" }, { start: "2027-03-31", end: "2027-03-31" })).toBe(true);
    expect(overlaps({ start: "2027-01-01", end: "2027-03-31" }, { start: "2020-01-01", end: "2020-12-31" })).toBe(false);
  });
});

describe("campaign list pages (t5-7)", () => {
  it("shows fifty campaigns a page, with the pages either side", () => {
    expect(campaignPageOf(30, 1)).toEqual({ page: 1, start: 0, end: 30, line: "", previous: null, next: null });
    expect(campaignPageOf(500, 2)).toEqual({ page: 2, start: 50, end: 100, line: "Campaigns 51 to 100 of 500.", previous: 1, next: 3 });
    // Past the end: the last page.
    expect(campaignPageOf(120, 9)).toMatchObject({ page: 3, start: 100, end: 120, next: null, previous: 2 });
  });

  it("reads the page from the address and links to a campaign's edit form", () => {
    expect(campaignPage("3")).toBe(3);
    expect(campaignPage("0")).toBe(1);
    expect(campaignPage("x")).toBe(1);
    expect(campaignPage(undefined)).toBe(1);
    expect(campaignsHref("/o/a/b/c", "running")).toBe("/o/a/b/c/campaigns");
    expect(campaignsHref("/o/a/b/c", "all", 2, "id1")).toBe("/o/a/b/c/campaigns?view=all&page=2&edit=id1#campaign-id1");
  });
});
