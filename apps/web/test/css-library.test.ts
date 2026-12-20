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
    const page = readFileSync(join(web, "app/css-lib/page.tsx"), "utf8");
    const missing = [...defined].filter((name) => !page.includes(name));
    expect(missing, "add these to app/css-lib/page.tsx").toEqual([]);
  });
});
