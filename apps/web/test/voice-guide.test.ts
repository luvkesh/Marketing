import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { FALLBACK_GUIDE, guideAudio, guideFor, guideKeyFor, VOICE_GUIDE } from "@/lib/voice-guide";

const pages = fileURLToPath(new URL("../app/o/[org]/b/[brand]/", import.meta.url));
const base = "/o/1/b/2";

describe("voice guide", () => {
  it("has a guide for every page in the menu and every brand page", () => {
    for (const item of NAV) expect(VOICE_GUIDE[item.segment], item.segment).toBeTruthy();
    const routes = readdirSync(pages, { withFileTypes: true })
      // "[...missing]" is the brand's not-found catch-all, not a page.
      .filter((d) => d.isDirectory() && !d.name.startsWith("[") && existsSync(`${pages}${d.name}/page.tsx`))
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

  it("has a recording of every guide, made from the words shown", () => {
    const dir = fileURLToPath(new URL("../public", import.meta.url));
    // The words each file was recorded from: change a guide's words and it must be recorded again.
    const words = JSON.parse(readFileSync(`${dir}/voice-guide/words.json`, "utf8")) as Record<string, string>;
    const all: Record<string, string> = { ...VOICE_GUIDE, fallback: FALLBACK_GUIDE };
    expect(Object.keys(words).sort()).toEqual(Object.keys(all).sort());
    for (const [key, text] of Object.entries(all)) {
      const file = `${dir}${guideAudio(key)}`;
      expect(existsSync(file), key).toBe(true);
      expect(statSync(file).size, key).toBeLessThan(120_000);
      expect(words[key], key).toBe(text);
    }
    expect(guideKeyFor(`${base}/studio/briefs/9`, base)).toBe("studio");
    expect(guideKeyFor(`${base}/nowhere`, base)).toBe("fallback");
  });
});
