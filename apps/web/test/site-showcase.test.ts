import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { FEATURES } from "@/lib/site";
import { CHANNELS, CHAPTERS, POWERS, STEPS, TEAM, VERSUS, stats } from "@/lib/site-showcase";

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
  Assistant: "d0.assistant",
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
  "One inbox": "community",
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

  it("shows only tools that are pages in the app's menu", () => {
    const pages = new Set(NAV.map((n) => n.segment));
    expect(POWERS.map((p) => p.title).sort()).toEqual(Object.keys(POWER_PAGE).sort());
    for (const p of POWERS) expect(pages, p.title).toContain(POWER_PAGE[p.title]);
  });

  it("connects only with platforms that have a connector", () => {
    const connectors = join(ROOT, "..", "api", "src", "mos", "connectors");
    for (const dir of ["instagram", "facebook_pages", "search_console", "ga4", "google_ads", "meta_ads", "whatsapp_cloud", "amazon_ses"]) {
      expect(existsSync(join(connectors, dir)), dir).toBe(true);
    }
    expect(CHANNELS).toHaveLength(9);
  });

  it("has a picture for every card", () => {
    const details = Object.values(CHAPTERS).flatMap((c) => c.details);
    for (const icon of [...TEAM, ...POWERS, ...STEPS, ...details].map((x) => x.icon)) {
      expect(existsSync(join(ROOT, "public", "art", "icons", `${icon}.webp`)), icon).toBe(true);
    }
  });

  it("gives every specialist a 3D superhero of its own", () => {
    const heroes = TEAM.map((t) => t.hero);
    expect(new Set(heroes).size).toBe(TEAM.length);
    for (const hero of heroes) {
      expect(existsSync(join(ROOT, "public", "art", "heroes", `${hero}.webp`)), hero).toBe(true);
    }
  });

  it("gives every feature chapter a headline and three details", () => {
    for (const f of FEATURES) {
      expect(CHAPTERS[f.art].lead.length).toBeGreaterThan(0);
      expect(CHAPTERS[f.art].details).toHaveLength(3);
    }
  });

  it("works its counts out from the product and makes no unmeasured claims", () => {
    const [team, tools] = stats();
    expect(team?.value).toBe(String(TEAM.length));
    expect(Number.parseInt(tools?.value ?? "0", 10)).toBeLessThanOrEqual(NAV.length);
    const words = JSON.stringify([TEAM, POWERS, VERSUS, STEPS, CHAPTERS]);
    expect(words).not.toMatch(/guarantee|best|#1|customers love|\d+\s?(%|x\b)|trusted by/i);
  });
});
