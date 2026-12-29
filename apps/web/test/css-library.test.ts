import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

/**
 * The design library rule (owner, 2026-12-20): the app, the landing page and the website draw
 * every style from one CSS library, packages/ui/src (styles.css and css/*.css), shown at /css-lib.
 * No page brings CSS of its own; something new goes into the library first. See CLAUDE.md.
 */
const web = fileURLToPath(new URL("..", import.meta.url));
const lib = fileURLToPath(new URL("../../../packages/ui/src", import.meta.url));

/**
 * Page-level CSS still waiting to move into the library, each with who moves it. This list may
 * only shrink: never add a file to it.
 */
const NOT_MOVED_YET = new Set([
  // The landing page's own styles: the landing thread moves them onto the library after PR 397.
  "app/landing.css",
]);

/**
 * Page code that may name a colour outright, each for a reason that will not go away: these are
 * colours owned by someone else, or values, not styles.
 */
const RAW_COLOURS_OK = new Set([
  // Each platform's own logo colours, as its brand guidelines ask (lib/channel-brands.ts).
  "components/channel-logo.tsx",
  // Google's, Microsoft's and Apple's own sign-in button marks, as their guidelines ask.
  "components/provider-logos.tsx",
  // The colour a person picks for a photo shoot: a value they choose, not a style of the page.
  "app/o/[org]/b/[brand]/studio/photo/photo-shoot.tsx",
]);

/**
 * Page code that still names a colour outright instead of a library token or class. This list
 * may only shrink: never add a file to it. Move the colour into packages/ui/src (a token or a
 * mos-* class shown on /css-lib), then take the file off the list.
 */
const RAW_COLOURS_NOT_MOVED_YET = new Set([
  "app/o/[org]/b/[brand]/payment-links/[link]/page.tsx", // bg-white behind the QR codes
  "app/pay/[token]/page.tsx", // bg-white behind the QR code
  "components/app-shell.tsx", // the brand square's gradient and text-white on the counts
  "components/command-palette.tsx", // backdrop:bg-black/30
  "components/drawer.tsx", // backdrop:bg-black/30
  "components/weight-allocator.tsx", // the share bars' palette
]);

const PALETTE = "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose";
const RAW_COLOUR = [
  // A hex colour in a string: fill="#d96570", "#ffffff".
  /["'`]#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})["'`]/,
  // A Tailwind arbitrary colour: bg-[#0c0f1d].
  /-\[#[0-9a-fA-F]{3,8}\]/,
  // rgb(), rgba(), hsl(), hsla() written in page code.
  /\b(?:rgba?|hsla?)\(/,
  // A Tailwind palette colour or white/black: text-white, bg-emerald-700, backdrop:bg-black/30.
  new RegExp(`\\b(?:text|bg|border|fill|stroke|ring|outline|from|via|to|shadow|decoration|divide|accent|caret)-(?:white|black|(?:${PALETTE})-\\d{2,3})\\b`),
  // A dark: variant: the theme comes from the library's tokens, not from per-page overrides.
  /\bdark:[a-z[]/,
];

function files(dir: string, keep: (path: string) => boolean): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name === ".next" || name.startsWith(".")) continue;
    const path = join(dir, name);
    if (statSync(path).isDirectory()) out.push(...files(path, keep));
    else if (keep(path)) out.push(path);
  }
  return out;
}

describe("design library", () => {
  it("the web app has no CSS of its own beyond the library's imports", () => {
    const css = files(web, (p) => p.endsWith(".css") && !p.includes("/public/") && !p.includes("/test-results/"))
      .map((p) => relative(web, p))
      .filter((p) => p !== "app/globals.css" && !NOT_MOVED_YET.has(p));
    expect(css, "move these into packages/ui/src/css and import them from styles.css").toEqual([]);
  });

  it("globals.css only imports the library", () => {
    const globals = readFileSync(join(web, "app/globals.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const rules = globals
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l && !l.startsWith("@import") && !l.startsWith("@source"));
    expect(rules).toEqual([]);
  });

  it("no component writes a <style> block", () => {
    const tsx = files(web, (p) => p.endsWith(".tsx") && !p.includes("/test/") && !p.includes("/e2e/"));
    const offenders = tsx.filter((p) => /<style[\s>]/.test(readFileSync(p, "utf8"))).map((p) => relative(web, p));
    expect(offenders).toEqual([]);
  });

  it("every library class is shown on the /css-lib page", () => {
    const sources = [join(lib, "styles.css"), ...files(join(lib, "css"), (p) => p.endsWith(".css"))];
    const defined = new Set<string>();
    for (const file of sources) {
      for (const m of readFileSync(file, "utf8").matchAll(/\.(mos-[a-z0-9-]+)/g)) defined.add(m[1]!);
    }
    // The landing page's library files name their parts sg-, sgm- (motion), sgs- (story) and sgd- (examples).
    for (const name of ["landing-story.css", "landing-motion.css", "landing-tiles.css"]) {
      for (const m of readFileSync(join(lib, "css", name), "utf8").matchAll(/\.(sg[mdst]?-[a-z0-9-]+)/g)) defined.add(m[1]!);
    }
    const page = readFileSync(join(web, "app/css-lib/page.tsx"), "utf8");
    const missing = [...defined].filter((name) => !page.includes(name));
    expect(missing, "add these to app/css-lib/page.tsx").toEqual([]);
  });

  it("the /css-lib section menu lists every section", () => {
    const page = readFileSync(join(web, "app/css-lib/page.tsx"), "utf8");
    const sections = [...page.matchAll(/<Section\s+id="([a-z0-9-]+)"/g)].map((m) => m[1]);
    const menu = page.slice(page.indexOf("const SECTIONS"), page.indexOf("] as const;", page.indexOf("const SECTIONS")));
    const listed = [...menu.matchAll(/\["([a-z0-9-]+)",/g)].map((m) => m[1]);
    expect(sections.length).toBeGreaterThan(10);
    expect(listed, "SECTIONS in app/css-lib/page.tsx must match the Section ids, in order").toEqual(sections);
  });

  it("page code names no raw colours", () => {
    const tsx = files(web, (p) => p.endsWith(".tsx") && !p.includes("/test/") && !p.includes("/e2e/")).map((p) => relative(web, p));
    const offenders = tsx.filter((p) => {
      if (RAW_COLOURS_OK.has(p) || RAW_COLOURS_NOT_MOVED_YET.has(p)) return false;
      const code = readFileSync(join(web, p), "utf8");
      return RAW_COLOUR.some((re) => re.test(code));
    });
    expect(offenders, "use a library token or mos-* class instead (packages/ui/src, shown on /css-lib)").toEqual([]);
  });

  it("text sizes are in rem, so text grows with the browser's own text size", () => {
    // A person who sets a larger text size in their browser changes the root font size only;
    // a size in px ignores it (round-two hunt: captions, menus and badges stayed small). The
    // landing film's own scenes are drawn to fixed pixel frames and keep px (landing*.css).
    const code = files(web, (p) => /\.tsx?$/.test(p) && !p.includes("/test/") && !p.includes("/e2e/"))
      .concat(files(lib, (p) => /\.tsx?$/.test(p)))
      .filter((p) => /\btext-\[\d+(?:\.\d+)?px\]/.test(readFileSync(p, "utf8")));
    const css = [join(lib, "styles.css"), ...files(join(lib, "css"), (p) => p.endsWith(".css") && !/\/landing[^/]*\.css$/.test(p))]
      .filter((p) => /(?:font-size|line-height):\s*\d+(?:\.\d+)?px/.test(readFileSync(p, "utf8")));
    expect([...code, ...css].map((p) => relative(web, p)), "write text-[0.8125rem] (13px = 0.8125rem), not text-[0.8125rem]").toEqual([]);
  });

  it("the raw colour lists hold only files that still need them", () => {
    const stale = [...RAW_COLOURS_OK, ...RAW_COLOURS_NOT_MOVED_YET].filter((p) => {
      let code: string;
      try {
        code = readFileSync(join(web, p), "utf8");
      } catch {
        return true;
      }
      return !RAW_COLOUR.some((re) => re.test(code));
    });
    expect(stale, "take these off the list: they no longer name a raw colour").toEqual([]);
  });
});
