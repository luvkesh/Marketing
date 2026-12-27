import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { CHANNEL_BRANDS } from "@/lib/channel-brands";
import { OUTCOMES, POWERS, TEAM, TEAM_POINTS, VERSUS } from "@/lib/site-showcase";
import { HUB, JOURNEY, MONDAY, PROOF, monthYear } from "@/lib/site-story";
import { EXPLAIN } from "@/lib/site-explainers";

const ROOT = join(__dirname, "..");
const API = join(ROOT, "..", "api", "src", "mos");
const icon = (name: string) => existsSync(join(ROOT, "public", "art", "icons", `${name}.webp`));

describe("landing page story: problem, then fix", () => {
  it("draws every channel with its official logo or a 3D picture, never a stand-in letter", () => {
    for (const c of [...MONDAY.map((m) => m.channel), ...HUB]) {
      if (c.logo) expect(Object.keys(CHANNEL_BRANDS), c.name).toContain(c.logo);
      else expect(c.icon && icon(c.icon), c.name).toBe(true);
    }
  });

  it("lists every platform a business can connect, once each, and none that it cannot", () => {
    const names = HUB.map((h) => h.name);
    expect(new Set(names).size).toBe(names.length);
    const asked = "X Threads YouTube Facebook Instagram Discord Pinterest LinkedIn TikTok Snapchat Reddit Bluesky Mastodon Tumblr Twitch Telegram Messenger Viber LINE WeChat";
    for (const name of [...asked.split(" "), "Google Business"]) expect(names, name).toContain(name);
    const cannot = "Quora Signal Josh Likee Tieba Xiaohongshu Picsart Qzone Weibo Douyin Kuaishou QQ";
    for (const name of cannot.split(" ")) expect(names, name).not.toContain(name);
  });

  it("ticks in the fix only channels with a live, registered connector, and marks the rest Soon", () => {
    const registry = readFileSync(join(API, "connectors", "registry.py"), "utf8");
    for (const h of HUB) {
      // Exactly one of the two: proof in the code, or "Soon" on the page.
      expect(Boolean(h.where) !== Boolean(h.soon), h.name).toBe(true);
      if (!h.where) continue;
      const pkg = h.where.connector;
      // A real connector, not a simulated twin (connectors/simulated/*) ...
      expect(pkg, h.name).toMatch(/^[a-z0-9_]+$/);
      expect(pkg, h.name).not.toBe("simulated");
      const file = join(API, "connectors", pkg, "__init__.py");
      expect(existsSync(file), h.name).toBe(true);
      const code = readFileSync(file, "utf8");
      expect(code, h.name).toContain("simulated=False");
      expect(code, h.name).not.toContain("simulated=True");
      // ... that this deployment registers.
      expect(registry, h.name).toMatch(new RegExp(`^from mos\\.connectors\\.${pkg}(\\.\\w+)? import `, "m"));
    }
    // Channels with only a simulated twin, or no code at all, may not carry a tick.
    for (const name of ["Snapchat", "Threads", "YouTube", "LinkedIn", "X", "WhatsApp", "Google Business"]) {
      expect(HUB.find((h) => h.name === name)?.soon, name).toBe(true);
    }
    // Channels whose live connector publishes are ticked, not "Soon".
    for (const name of ["Discord", "Bluesky", "Telegram", "Viber", "LINE", "Mastodon"]) {
      expect(HUB.find((h) => h.name === name)?.where, name).toBeTruthy();
    }
  });

  it("uses only public research, each with its publisher, title, month, sample and link", () => {
    expect(PROOF.length).toBeGreaterThan(0);
    for (const p of PROOF) {
      expect(p.url, p.says).toMatch(/^https:\/\/[a-z0-9.-]+\.[a-z]{2,}\//);
      expect(p.publisher && p.title && p.sample, p.says).toBeTruthy();
      expect(p.date).toMatch(/^20\d\d-(0[1-9]|1[0-2])$/);
      expect(monthYear(p.date)).toMatch(/^[A-Z][a-z]+ 20\d\d$/);
    }
  });

  it("keeps figures in the research cards only, and claims nothing it cannot back", () => {
    const ours = JSON.stringify([MONDAY, EXPLAIN, HUB, TEAM, TEAM_POINTS, POWERS, VERSUS, OUTCOMES, JOURNEY]);
    expect(ours).not.toMatch(/\d+\s?%|guarantee|customers love|trusted by|testimonial|fortune 500/i);
  });

  it("tells how it works in the film's four steps, each with its own section", () => {
    expect(JOURNEY.map((s) => s.label)).toEqual(["Step one", "Step two", "Step three", "Every week"]);
    expect(new Set(JOURNEY.map((s) => s.id)).size).toBe(JOURNEY.length);
  });

});
