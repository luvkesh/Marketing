import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { CHANNEL_BRANDS } from "@/lib/channel-brands";
import { OUTCOMES, POWERS, TEAM, TEAM_POINTS, VERSUS } from "@/lib/site-showcase";
import { DEMANDS, EVERYWHERE, HUB, JOURNEY, PROOF, monthYear } from "@/lib/site-story";

const ROOT = join(__dirname, "..");
const API = join(ROOT, "..", "api", "src", "mos");
const icon = (name: string) => existsSync(join(ROOT, "public", "art", "icons", `${name}.webp`));

describe("landing page story: problem, then fix", () => {
  it("draws every channel with its official logo or a 3D picture, or its initial when it is only coming", () => {
    for (const c of [...EVERYWHERE, ...HUB]) {
      if (c.logo) expect(Object.keys(CHANNEL_BRANDS), c.name).toContain(c.logo);
      else if (c.icon) expect(icon(c.icon), c.name).toBe(true);
      else expect(HUB.find((h) => h.name === c.name)?.soon, c.name).toBe(true);
    }
  });

  it("lists every platform the owner named, once each", () => {
    const names = HUB.map((h) => h.name);
    expect(new Set(names).size).toBe(names.length);
    const asked = "X Threads YouTube Facebook Instagram Discord Pinterest LinkedIn TikTok Snapchat Reddit Quora Douyin Kuaishou Josh Bluesky Mastodon Tumblr Weibo Twitch Tieba Xiaohongshu Picsart Telegram Messenger Signal Viber LINE QQ Qzone WeChat Likee";
    for (const name of [...asked.split(" "), "Google Business"]) expect(names, name).toContain(name);
  });

  it("ticks in the fix only channels the API's code reaches, and marks the rest Soon", () => {
    for (const h of HUB) {
      // Exactly one of the two: proof in the code, or "Soon" on the page.
      expect(Boolean(h.where) !== Boolean(h.soon), h.name).toBe(true);
      if (!h.where) continue;
      const file = join(API, h.where.file);
      expect(existsSync(file), h.name).toBe(true);
      expect(readFileSync(file, "utf8"), h.name).toContain(h.where.has);
    }
    // No channel the app has no code for may carry a tick.
    for (const name of ["Snapchat", "Threads"]) expect(HUB.find((h) => h.name === name)?.soon, name).toBe(true);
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
    const ours = JSON.stringify([DEMANDS, EVERYWHERE, HUB, TEAM, TEAM_POINTS, POWERS, VERSUS, OUTCOMES, JOURNEY]);
    expect(ours).not.toMatch(/\d+\s?%|guarantee|customers love|trusted by|testimonial|fortune 500/i);
  });

  it("tells how it works in the film's four steps, each with its own section", () => {
    expect(JOURNEY.map((s) => s.label)).toEqual(["Step one", "Step two", "Step three", "Every week"]);
    expect(new Set(JOURNEY.map((s) => s.id)).size).toBe(JOURNEY.length);
  });

});
