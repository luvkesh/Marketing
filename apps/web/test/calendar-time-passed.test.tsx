import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Chip } from "@/app/o/[org]/b/[brand]/calendar/chip";
import { Board, ListView } from "@/app/o/[org]/b/[brand]/calendar/views";
import type { Entry } from "@/lib/calendar";
import { TIME_PASSED } from "@/lib/calendar-past";

const now = "2026-12-22T18:00:00";
const entry = (id: string, planned_local: string, status: Entry["status"] = "planned") =>
  ({
    id,
    topic: `Post ${id}`,
    channel: "instagram",
    format: "feed_post",
    status,
    planned_local,
    timezone: "Asia/Kolkata",
    data_realm: "live",
    objective_id: "g",
    kpi_key: "er_reach",
    campaign_id: null,
    version: 1,
  }) as unknown as Entry;

const past = entry("past", "2026-12-15T09:00:00");
const future = entry("future", "2026-12-30T09:00:00");
const names = { objective: new Map(), kpi: new Map(), campaign: new Map(), pillar: new Map(), audience: new Map() } as never;
const count = (html: string) => html.split(TIME_PASSED).length - 1;

describe("a planned entry whose time passed says so in every view (B8)", () => {
  it("in a month day's one-line chip, in words, as in the week view", () => {
    expect(count(renderToStaticMarkup(<Chip e={past} href="/x" now={now} />))).toBe(1);
    expect(count(renderToStaticMarkup(<Chip e={future} href="/x" now={now} />))).toBe(0);
    expect(count(renderToStaticMarkup(<Chip e={past} href="/x" layout="card" now={now} />))).toBe(1);
  });

  it("in the list and on the board", () => {
    // The list draws each entry twice, as a phone card and as a table row (one is hidden by
    // screen size): the past entry is marked in both, the future one in neither.
    expect(count(renderToStaticMarkup(<ListView entries={[past, future]} names={names} href={(id) => id} now={now} />))).toBe(2);
    expect(
      count(renderToStaticMarkup(<Board entries={[past, future]} org="o" brand="b" href={(id) => id} canPlan={false} now={now} />)),
    ).toBe(1);
  });
});
