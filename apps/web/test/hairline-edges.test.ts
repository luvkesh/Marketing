import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

/**
 * Safari on a 1x (non-Retina) screen draws a `box-shadow` ring with a 0.5px spread only on
 * the right and bottom: cards, tabs and dialogs lost their top and left edges there. Edges use
 * a 1px ring at half the colour instead (looks the same on Retina).
 */
const roots = [
  fileURLToPath(new URL("..", import.meta.url)),
  fileURLToPath(new URL("../../../packages/ui/src", import.meta.url)),
];
const SKIP = new Set(["node_modules", ".next", "test-results", "e2e", "test"]);

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    if (SKIP.has(name)) return [];
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(css|tsx|ts)$/.test(name) ? [path] : [];
  });
}

describe("hairline edges", () => {
  it("no box-shadow ring has a half-pixel spread", () => {
    const found = roots.flatMap((root) =>
      files(root)
        .filter((path) => /0[ _]0[ _]0[ _]0?\.5px/.test(readFileSync(path, "utf8")))
        .map((path) => relative(root, path)),
    );
    expect(found).toEqual([]);
  });
});
