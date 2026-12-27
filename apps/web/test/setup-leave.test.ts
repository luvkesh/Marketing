import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

/**
 * Setup's Back and "Skip for now" were plain links, so answers typed but not saved were lost
 * without a word (t2, 2026-12-22). They ask first now, and so does closing or reloading.
 */
const page = readFileSync(fileURLToPath(new URL("../app/o/[org]/b/[brand]/setup/page.tsx", import.meta.url)), "utf8");

describe("leaving a setup step", () => {
  it("asks first on Back and Skip for now", () => {
    const back = page.slice(page.indexOf("function BackLink"), page.indexOf("function SkipLink"));
    const skip = page.slice(page.indexOf("function SkipLink"), page.indexOf("function ContinueBar"));
    expect(back).toContain("<LeaveLink");
    expect(skip).toContain("<LeaveLink");
    expect(back).not.toContain("<Link ");
    expect(skip).not.toContain("<Link ");
  });

  it("asks first on the Continue of Your ads and Connect your accounts too (r4-01)", () => {
    const bar = page.slice(page.indexOf("function ContinueBar"), page.indexOf("function OrbitArt"));
    expect(bar).toContain("<LeaveLink");
    expect(bar).not.toContain("<Link ");
  });

  it("notes each step's answers again when the step changes", () => {
    expect(page).toMatch(/<UnsavedGuard key=\{`\$\{step\}/);
  });
});
