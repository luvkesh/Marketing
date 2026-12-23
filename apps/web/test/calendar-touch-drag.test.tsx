import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Chip, EDGE_PX, edgeStep } from "@/app/o/[org]/b/[brand]/calendar/chip";
import type { Entry } from "@/lib/calendar";

describe("edgeStep (auto-scroll while a chip is dragged by touch)", () => {
  it("does nothing away from the edges", () => {
    expect(edgeStep(400, 0, 800)).toBe(0);
    expect(edgeStep(EDGE_PX + 1, 0, 800)).toBe(0);
    expect(edgeStep(800 - EDGE_PX - 1, 0, 800)).toBe(0);
  });

  it("scrolls back near the top and on near the bottom, faster nearer the edge", () => {
    expect(edgeStep(30, 0, 800)).toBeLessThan(0);
    expect(edgeStep(5, 0, 800)).toBeLessThan(edgeStep(50, 0, 800));
    expect(edgeStep(770, 0, 800)).toBeGreaterThan(0);
    expect(edgeStep(799, 0, 800)).toBeGreaterThan(edgeStep(750, 0, 800));
  });

  it("measures from the bottom of a sticky top bar, and scrolls at full speed over it", () => {
    expect(edgeStep(100, 56, 800)).toBeLessThan(0);
    expect(edgeStep(20, 56, 800)).toBe(edgeStep(0, 56, 800));
  });

  it("never scrolls a box too short for two edges", () => {
    expect(edgeStep(10, 0, EDGE_PX * 2)).toBe(0);
  });
});

describe("Chip post-mark tag", () => {
  const entry = {
    id: "e1",
    topic: "Christmas offer reel",
    channel: "instagram",
    format: "feed_post",
    status: "planned",
    planned_local: "2026-12-23T10:00:00",
    timezone: "Asia/Kolkata",
    data_realm: "live",
    objective_id: "g",
    kpi_key: "er_reach",
    campaign_id: null,
    version: 1,
  } as unknown as Entry;

  it("puts the tag's words in a part that can end in an ellipsis, and keeps them whole in the name", () => {
    const html = renderToStaticMarkup(<Chip e={entry} href="/x" mark={{ label: "To post by hand", tone: "warning" }} />);
    expect(html).toContain('<span class="cal-chip-tag-text">To post by hand</span>');
    expect(html).toMatch(/aria-label="[^"]*To post by hand/);
  });
});
