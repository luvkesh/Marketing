import { describe, expect, it } from "vitest";

import {
  axisLabel,
  chartHeight,
  END_LABEL_ROOM,
  keptParams,
  partialNote,
  returnSearch,
  TREND_FIELDS,
  withCalculation,
  bucketLabel,
  describePoint,
  layout,
  nearest,
  niceTicks,
  summary,
  tickLabel,
  type TrendPoint,
  trendQuery,
  trendSearch,
} from "@/lib/trends";

const window = { start: "2026-11-12", end: "2026-12-11" };
const point = (start: string, value: string | null, extra: Partial<TrendPoint> = {}): TrendPoint => ({
  start,
  end: start,
  value,
  reason: value === null ? "no data for this scope and period" : null,
  classification: value === null ? "unavailable" : "calculated",
  provisional: false,
  currency: null,
  days: 1,
  daysWithData: value === null ? 0 : 1,
  ...extra,
});

describe("trend filters", () => {
  it("reads only a well-formed trend from the URL", () => {
    expect(trendQuery({}, window)).toBeNull();
    expect(trendQuery({ trend: "DROP TABLE" }, window)).toBeNull();
    expect(trendQuery({ trend: "ctr" }, window)).toEqual({
      kpi: "ctr",
      by: "day",
      from: "2026-11-12",
      to: "2026-12-11",
      realm: "live",
      channel: null,
    });
    const q = trendQuery(
      { trend: "ctr", by: "week", from: "2026-11-01", to: "2026-11-30", data: "demo", channel: "meta" },
      window,
    );
    expect(q).toMatchObject({ by: "week", from: "2026-11-01", realm: "demo", channel: "meta" });
    expect(trendQuery({ trend: "ctr", by: "hour", from: "1 Nov", channel: "Not ok" }, window)).toMatchObject({
      by: "day",
      from: "2026-11-12",
      channel: null,
    });
    expect(trendSearch(q!)).toBe("trend=ctr&by=week&from=2026-11-01&to=2026-11-30&data=demo&channel=meta");
  });
});

describe("the address the Results forms keep", () => {
  const query = {
    sample: "1",
    days: "7",
    calculation: "c1",
    trend: "impressions",
    by: "week",
    from: "2026-11-01",
    to: "2026-11-30",
    data: "demo",
  };

  it("sends the switch, the period and the open number along with the trend form", () => {
    expect(keptParams(query, TREND_FIELDS)).toEqual([
      ["sample", "1"],
      ["days", "7"],
      ["calculation", "c1"],
    ]);
    expect(keptParams({ tag: ["a", "b"], gone: undefined }, [])).toEqual([
      ["tag", "a"],
      ["tag", "b"],
    ]);
  });

  it("comes back after Calculate with sample, days and the trend, and the new calculation only", () => {
    const back = returnSearch(query, trendQuery(query, window));
    expect(back).toBe("sample=1&days=7&trend=impressions&by=week&from=2026-11-01&to=2026-11-30&data=demo");
    expect(withCalculation(back, "c2")).toBe(`${back}&calculation=c2`);
    expect(returnSearch({ sample: "1", days: "30", calculation: "c1" }, null)).toBe("sample=1&days=30");
    expect(withCalculation("", "c3")).toBe("calculation=c3");
  });
});

describe("bucket labels", () => {
  it("names days, weeks and months", () => {
    expect(bucketLabel("2026-11-02", "day")).toBe("2 Nov 2026");
    expect(bucketLabel("2026-11-02", "week")).toBe("Week of 2 Nov 2026");
    expect(bucketLabel("2026-11-01", "month")).toBe("Nov 2026");
    expect(axisLabel("2026-11-02", "week")).toBe("2 Nov");
    expect(axisLabel("2026-12-01", "month")).toBe("Dec 2026");
  });
});

describe("axis ticks", () => {
  it("are round numbers that include zero", () => {
    expect(niceTicks(1, 1.85)).toEqual([0, 0.5, 1, 1.5, 2]);
    expect(niceTicks(120, 980)).toEqual([0, 250, 500, 750, 1000]);
    expect(niceTicks(-3, 7)).toEqual([-5, -2.5, 0, 2.5, 5, 7.5]);
    expect(niceTicks(0, 0)).toEqual([0, 0.25, 0.5, 0.75, 1]);
  });

  it("are labelled in the KPI's unit", () => {
    expect(tickLabel(1.5, "percent", null)).toBe("1.5%");
    expect(tickLabel(3, "ratio", null)).toBe("3×");
    expect(tickLabel(1200, "count", null)).toBe("1,200");
    expect(tickLabel(25000, "count", null)).toBe("25K");
    expect(tickLabel(12.5, "currency", "INR")).toBe("₹12.50");
  });
});

describe("chart layout", () => {
  const points = [
    point("2026-11-01", "1.00"),
    point("2026-11-02", "1.10"),
    point("2026-11-03", null),
    point("2026-11-04", "1.30"),
    point("2026-11-05", null),
    point("2026-11-06", "1.50"),
    point("2026-11-07", "1.60"),
  ];

  it("breaks the line where a point is unavailable instead of drawing zero", () => {
    const l = layout(points);
    expect(l.runs).toEqual([[0, 1], [3], [5, 6]]);
    expect(l.solid).toEqual([
      [0, 1],
      [5, 6],
    ]);
    expect(l.dashed).toEqual([]);
    expect(l.ys[2]).toBeNull();
    expect(l.dots).toEqual([0, 1, 3, 5, 6]);
    expect(l.last).toBe(6);
    expect(l.xs[0]).toBe(l.plot.left);
    expect(l.xs[6]).toBe(l.plot.right);
    // Higher values sit higher on the chart; the axis starts at zero.
    expect(l.ys[6]!).toBeLessThan(l.ys[0]!);
    expect(l.ticks[0]).toEqual({ value: 0, y: l.plot.bottom });
  });

  it("dashes the line into a partial bucket and draws it hollow", () => {
    const weeks = [
      point("2026-10-26", "5", { days: 7, daysWithData: 1 }),
      point("2026-11-02", "35", { days: 7, daysWithData: 7 }),
      point("2026-11-09", "36", { days: 7, daysWithData: 7 }),
      point("2026-11-16", "4", { days: 7, daysWithData: 1 }),
    ];
    const l = layout(weeks);
    expect(l.solid).toEqual([[1, 2]]);
    expect(l.dashed).toEqual([
      [0, 1],
      [2, 3],
    ]);
    expect(l.partial).toEqual([0, 3]);
    expect(partialNote(weeks[0]!)).toBe("Partial: data for 1 of 7 days");
    expect(partialNote(weeks[1]!)).toBeNull();
    expect(partialNote(point("2026-11-01", null, { days: 7 }))).toBeNull();
    expect(describePoint(weeks[3]!, "count", "week")).toBe("Week of 16 Nov 2026: 4, partial: data for 1 of 7 days");
  });

  it("marks only isolated and last points when there are many", () => {
    const many = Array.from({ length: 60 }, (_, i) =>
      point(`2026-0${1 + Math.floor(i / 30)}-${String((i % 30) + 1).padStart(2, "0")}`, i === 10 || i === 12 ? null : "5"),
    );
    const l = layout(many);
    expect(l.dots).toEqual([11, 59]);
    expect(l.xLabels[0]).toBe(0);
    expect(l.xLabels[l.xLabels.length - 1]).toBe(59);
    expect(l.xLabels.length).toBeLessThanOrEqual(6);
  });

  it("centres a single point and handles a trend with no data", () => {
    const one = layout([point("2026-11-01", "4")]);
    expect(one.xs).toEqual([(one.plot.left + one.plot.right) / 2]);
    expect(one.xLabels).toEqual([0]);
    const empty = layout([point("2026-11-01", null), point("2026-11-02", null)]);
    expect(empty.runs).toEqual([]);
    expect(empty.last).toBeNull();
    expect(empty.ticks.map((t) => t.value)).toEqual([0, 0.25, 0.5, 0.75, 1]);
  });

  it("lays out at a phone card's real width with fewer x labels", () => {
    const many = Array.from({ length: 30 }, (_, i) => point(`2026-11-${String(i + 1).padStart(2, "0")}`, "5"));
    expect(chartHeight(246)).toBe(180);
    expect(chartHeight(720)).toBe(240);
    expect(chartHeight(1200)).toBe(240);
    const phone = layout(many, 246, chartHeight(246));
    expect(phone.width).toBe(246);
    expect(phone.height).toBe(180);
    expect(phone.plot.right).toBe(246 - phone.endRoom);
    expect(phone.endRoom).toBeLessThan(END_LABEL_ROOM);
    expect(phone.xLabels.length).toBe(2);
    expect(phone.xLabels).toEqual([0, 29]);
    const desktop = layout(many);
    expect(desktop.endRoom).toBe(END_LABEL_ROOM);
    expect(desktop.plot).toEqual({ left: 64, right: 640, top: 16, bottom: 212 });
    expect(desktop.xLabels.length).toBe(6);
  });

  it("finds the nearest point for the crosshair", () => {
    expect(nearest([10, 20, 30], 24)).toBe(1);
    expect(nearest([10, 20, 30], 99)).toBe(2);
  });

  it("describes points and the whole trend in words", () => {
    expect(describePoint(points[0]!, "percent", "day")).toBe("1 Nov 2026: 1.00%");
    expect(describePoint(points[2]!, "percent", "day")).toBe(
      "3 Nov 2026: unavailable (no data for this scope and period)",
    );
    expect(describePoint(point("2026-11-02", "4", { provisional: true }), "count", "week")).toBe(
      "Week of 2 Nov 2026: 4, may still change",
    );
    expect(summary("Click-through rate", points, "day")).toBe(
      "Click-through rate by day, 1 Nov 2026 to 7 Nov 2026: 5 of 7 points available.",
    );
  });
});
