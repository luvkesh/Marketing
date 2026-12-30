import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { AGENT_COUNT, CHIEF, DAY, MORE_AGENTS, OUTCOMES, POWERS, TEAM, TEAM_POINTS, VERSUS, stats } from "@/lib/site-showcase";

const ROOT = join(__dirname, "..");
const AGENTS = join(ROOT, "..", "api", "src", "mos", "agents", "definitions");

/** Each role on the landing page and the agent definition behind it. */
const ROLE_AGENT: Record<string, string> = {
  Strategist: "cmo.planner",
  "Market researcher": "d2.market_researcher",
  "Search analyst": "d2.keyword_analyst",
  "Ideas scout": "d3.opportunity_analyst",
  Copywriter: "d4.copywriter",
  "Social writer": "d4.social_writer",
  "Brand guardian": "d5.brand_guardian",
  "SEO strategist": "d7.seo_strategist",
  "Community manager": "d9.community_manager",
  "Data analyst": "d10.data_analyst",
};

/** Each tool card and the page in the app's menu that does it. */
const POWER_PAGE: Record<string, string> = {
  "Competitor watch": "competitors",
  Reviews: "reviews",
  "Festivals & seasons": "festivals",
  Trends: "trends",
  "Page tests": "page-tests",
  Money: "money",
  Leads: "leads",
  "One inbox": "inbox",
  "What customers say": "voice",
  Creators: "creators",
  "Scheduled tasks": "schedules",
  Ask: "ask",
};

function activeAgents(): Set<string> {
  const active = new Set<string>();
  for (const dept of readdirSync(AGENTS, { withFileTypes: true })) {
    if (!dept.isDirectory()) continue;
    for (const file of readdirSync(join(AGENTS, dept.name))) {
      if (!file.endsWith(".yaml")) continue;
      const text = readFileSync(join(AGENTS, dept.name, file), "utf8");
      const id = /^id:\s*(\S+)/m.exec(text)?.[1];
      if (id && /^status:\s*active\s*$/m.test(text)) active.add(id);
    }
  }
  return active;
}

describe("landing page showcase", () => {
  it("lists only AI team members that are active in the product", () => {
    const active = activeAgents();
    expect(TEAM.map((t) => t.role).sort()).toEqual(Object.keys(ROLE_AGENT).sort());
    for (const t of TEAM) expect(active, t.role).toContain(ROLE_AGENT[t.role]);
  });

  it("puts Chief MO between you and the team, and counts every active agent (owner, 2026-12-30)", () => {
    const active = activeAgents();
    expect(active).toContain("d0.assistant");
    expect(TEAM.map((t) => t.role)).not.toContain(CHIEF.role);
    expect(existsSync(join(ROOT, "public", "art", "heroes", `${CHIEF.hero}.webp`))).toBe(true);
    // The film says the same number (website film, 2026-12-30): every active agent, Chief MO included.
    expect(AGENT_COUNT).toBe(active.size);
    // Every active agent is on the page once: pictured, Chief MO, or named under the pictures.
    const shown = [...Object.values(ROLE_AGENT), "d0.assistant", ...MORE_AGENTS.map((m) => m.id)];
    expect(new Set(shown).size).toBe(shown.length);
    expect([...shown].sort()).toEqual([...active].sort());
  });

  it("walks one day in order, each moment done by a pictured team member or Chief MO", () => {
    const pictured = new Map<string, string>([...TEAM.map((t) => [t.role, t.hero] as const), [CHIEF.role, CHIEF.hero]]);
    for (const d of DAY) {
      expect(pictured.get(d.who), d.who).toBe(d.hero);
      expect(existsSync(join(ROOT, "public", "art", "heroes", `${d.hero}.webp`))).toBe(true);
    }
    const times = DAY.map((d) => d.time);
    expect([...times].sort()).toEqual(times);
    expect(new Set(DAY.map((d) => d.sky)).size).toBe(DAY.length);
  });

  it("shows only tools that are pages in the app's menu", () => {
    const pages = new Set(NAV.map((n) => n.segment));
    expect(POWERS.map((p) => p.title).sort()).toEqual(Object.keys(POWER_PAGE).sort());
    for (const p of POWERS) expect(pages, p.title).toContain(POWER_PAGE[p.title]);
  });

  it("has a picture for every card", () => {
    for (const icon of [...TEAM, ...POWERS, ...OUTCOMES, ...VERSUS].map((x) => x.icon)) {
      expect(existsSync(join(ROOT, "public", "art", "icons", `${icon}.webp`)), icon).toBe(true);
    }
  });

  it("gives each line of the old way and the new way an icon of its own", () => {
    expect(new Set(VERSUS.map((v) => v.icon)).size).toBe(VERSUS.length);
    expect(new Set(VERSUS.map((v) => v.was)).size).toBe(VERSUS.length);
  });

  it("gives every specialist a 3D superhero of its own", () => {
    const heroes = TEAM.map((t) => t.hero);
    expect(new Set(heroes).size).toBe(TEAM.length);
    for (const hero of heroes) {
      expect(existsSync(join(ROOT, "public", "art", "heroes", `${hero}.webp`)), hero).toBe(true);
    }
  });

  it("works its counts out from the product and makes no unmeasured claims", () => {
    const [team, tools] = stats();
    expect(team?.value).toBe(String(AGENT_COUNT));
    expect(Number.parseInt(tools?.value ?? "0", 10)).toBeLessThanOrEqual(NAV.length);
    const words = JSON.stringify([TEAM, TEAM_POINTS, POWERS, VERSUS, OUTCOMES]);
    expect(words).not.toMatch(/guarantee|best|#1|customers love|\d+\s?(%|x\b)|trusted by/i);
  });
});
