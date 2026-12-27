import { describe, expect, it } from "vitest";

import { ART } from "@/lib/art";
import { NAV } from "@/lib/nav";
import {
  ASK_TO_CONNECT,
  connectionOf,
  FLOW_CHANNELS,
  flowRows,
  homeRows,
  pageLinkLabel,
  realOpen,
  STEP_INFO,
  STEPS,
  stepsFor,
  stepWords,
} from "@/lib/how-it-works";

const channel = (key: string) => FLOW_CHANNELS.find((c) => c.key === key)!;
const account = (c: string, data_realm = "live", status = "connected") => ({ channel: c, data_realm, status });

const TOKEN_ONLY = ["mastodon", "bluesky", "telegram", "viber", "line"];

describe("how it works", () => {
  it("is a menu page, and every step and channel has a real picture and page", () => {
    expect(NAV.find((i) => i.segment === "how-it-works")?.label).toBe("How it works");
    for (const step of STEPS) expect(ART).toContain(STEP_INFO[step].art);
    const segments = NAV.map((i) => i.segment);
    for (const c of FLOW_CHANNELS) {
      expect(segments, c.key).toContain(c.page);
      if ("art" in c.logo) expect(ART).toContain(c.logo.art);
      // Mastodon, Bluesky, Telegram, Viber and LINE have no practice account: they connect only to the real one.
      expect(c.practice.connect, c.key).toBe(TOKEN_ONLY.includes(c.key) ? "todo" : "practice");
    }
  });

  it("claims live only where a real connector exists", () => {
    // Real accounts today: Instagram and Facebook posts and numbers, the website's Google numbers, email,
    // and Mastodon, Bluesky, Telegram, Viber, LINE and Discord posts (text only, no numbers or replies).
    const live = FLOW_CHANNELS.filter((c) => c.real).map((c) => c.key);
    expect(live).toEqual(["instagram", "facebook", "email", "website", ...TOKEN_ONLY, "discord"]);
    for (const key of [...TOKEN_ONLY, "discord"]) {
      expect(channel(key).real!.publish).toBe("live");
      expect(channel(key).real!.replies).toBe("none");
      expect(channel(key).real!.results).toBe("none");
    }
    // Instagram and Facebook post by themselves; no real account answers comments yet.
    for (const key of ["instagram", "facebook"]) {
      expect(channel(key).real!.publish).toBe("live");
      expect(channel(key).real!.replies).toBe("practice");
      expect(channel(key).toGoLive).toBe("");
    }
    expect(channel("website").real!.publish).toBe("practice");
    expect(channel("email").real!.publish).toBe("live");
  });

  it("reads the business's own connection: real wins, revoked doesn't count, failed needs fixing", () => {
    const ig = channel("instagram");
    expect(connectionOf(ig, [])).toBe("none");
    expect(connectionOf(ig, [account("instagram", "demo")])).toBe("practice");
    expect(connectionOf(ig, [account("instagram", "demo"), account("instagram")])).toBe("real");
    expect(connectionOf(ig, [account("instagram", "live", "revoked")])).toBe("none");
    expect(connectionOf(ig, [account("instagram", "live", "expired")])).toBe("broken");
    expect(connectionOf(channel("website"), [account("organic_search")])).toBe("real");
    expect(connectionOf(channel("ads"), [account("google_ads", "demo")])).toBe("practice");
    // A channel with no real connector never reads as real.
    expect(connectionOf(channel("linkedin"), [account("linkedin")])).toBe("practice");
  });

  it("gives each step a state: planning always works, the rest waits for an account", () => {
    const ig = channel("instagram");
    expect(stepsFor(ig, "none")).toEqual(["todo", "live", "live", "live", "live", "todo", "todo", "todo"]);
    expect(stepsFor(ig, "real")).toEqual(["live", "live", "live", "live", "live", "live", "practice", "live"]);
    expect(stepsFor(channel("email"), "none")[6]).toBe("none");
    expect(stepWords(ig, "publish", "live")).toBe("Posts itself");
    expect(stepWords(ig, "publish", "todo")).toBe("Connect first");
    expect(stepWords(ig, "approve", "live")).toBe("Live");
  });

  it("puts connected channels first on Home", () => {
    const rows = flowRows([account("email"), account("whatsapp", "demo")]);
    expect(rows).toHaveLength(FLOW_CHANNELS.length);
    expect(homeRows(rows, 3).map((r) => r.channel.key)).toEqual(["email", "whatsapp", "instagram"]);
  });

  it("speaks to the business, not the platform operator", () => {
    for (const c of FLOW_CHANNELS) {
      expect(c.toGoLive, c.key).not.toMatch(/\bAPI\b|app review|token|developer|credits|access/i);
    }
  });

  it("offers a practice account, not the real one, while the real link is not open", () => {
    const ig = channel("instagram");
    const closed = [{ channel: "instagram", simulated: false, connectable: false }, { channel: "instagram", simulated: true, connectable: true }];
    expect(realOpen(ig, closed)).toBe(false);
    expect(realOpen(ig, [{ channel: "instagram", simulated: false, connectable: true }])).toBe(true);
    // A channel with no real connection in the app never offers one.
    expect(realOpen(channel("linkedin"), [{ channel: "linkedin", simulated: false, connectable: true }])).toBe(false);
    expect(flowRows([], closed).find((r) => r.channel.key === "instagram")?.realOpen).toBe(false);
    expect(flowRows([])[0]?.realOpen).toBeNull();
  });
});

describe("how it works: links say where they go", () => {
  it("a channel planned in the Calendar says so, not \"Open Instagram\"", () => {
    for (const channel of FLOW_CHANNELS) {
      const label = pageLinkLabel(channel);
      if (channel.page === "calendar") expect(label).toBe(`Plan ${channel.name} posts in the Calendar`);
      else expect(label).not.toMatch(/Calendar/);
    }
    expect(pageLinkLabel({ name: "Reddit", page: "conversations" })).toBe("Open Conversations");
    expect(pageLinkLabel({ name: "Email", page: "email" })).toBe("Open Email");
  });
  it("tells someone who may not connect accounts who can", () => {
    expect(ASK_TO_CONNECT).toMatch(/your Super Admin or an admin/);
  });
});
