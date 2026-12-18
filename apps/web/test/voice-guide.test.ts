import { readdirSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { FALLBACK_GUIDE, guideFor, pickVoice, VOICE_GUIDE } from "@/lib/voice-guide";

const pages = fileURLToPath(new URL("../app/o/[org]/b/[brand]/", import.meta.url));
const base = "/o/1/b/2";

describe("voice guide", () => {
  it("has a guide for every page in the menu and every brand page", () => {
    for (const item of NAV) expect(VOICE_GUIDE[item.segment], item.segment).toBeTruthy();
    const routes = readdirSync(pages, { withFileTypes: true })
      .filter((d) => d.isDirectory() && existsSync(`${pages}${d.name}/page.tsx`))
      .map((d) => d.name);
    for (const segment of routes) expect(VOICE_GUIDE[segment], segment).toBeTruthy();
  });

  it("names the page by its menu label and stays short", () => {
    for (const item of NAV) {
      const text = VOICE_GUIDE[item.segment] ?? "";
      const label = item.label.replace("&", "and").toLowerCase();
      expect(text.toLowerCase(), item.segment).toContain(label);
      expect(text.length, item.segment).toBeLessThanOrEqual(260);
    }
  });

  it("reads the guide by the first segment under the brand", () => {
    expect(guideFor(`${base}/home`, base)).toBe(VOICE_GUIDE.home);
    expect(guideFor(`${base}/studio/briefs/9`, base)).toBe(VOICE_GUIDE.studio);
    expect(guideFor(`${base}/nowhere`, base)).toBe(FALLBACK_GUIDE);
    expect(guideFor("/o/1", base)).toBe(FALLBACK_GUIDE);
  });

  it("prefers a voice on the device in the page's language", () => {
    const remote = { name: "remote", lang: "en-IN", localService: false, default: false };
    const localUs = { name: "local-us", lang: "en-US", localService: true, default: false };
    const localIn = { name: "local-in", lang: "en_IN", localService: true, default: false };
    const hindi = { name: "hindi", lang: "hi-IN", localService: true, default: true };
    expect(pickVoice([remote, localUs, localIn, hindi], "en-IN")?.name).toBe("local-in");
    expect(pickVoice([remote, localUs, hindi], "en-IN")?.name).toBe("local-us");
    expect(pickVoice([remote, hindi], "en-IN")?.name).toBe("remote");
    expect(pickVoice([hindi], "fr-FR")?.name).toBe("hindi");
    expect(pickVoice([], "en-IN")).toBeUndefined();
  });
});
