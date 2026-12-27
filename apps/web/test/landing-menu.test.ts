import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const SRC = readFileSync(join(__dirname, "..", "components", "landing-menu.tsx"), "utf8");

describe("landing page menu (t1-6)", () => {
  it("closes on a tap outside it and on Escape while open, not only on a link", () => {
    expect(SRC).toContain("onToggle={(e) => setOpen(e.currentTarget.open)}");
    expect(SRC).toMatch(/addEventListener\("pointerdown", onDown\)/);
    expect(SRC).toMatch(/!el\.contains\(e\.target\)\) el\.open = false/);
    expect(SRC).toMatch(/e\.key !== "Escape"/);
    expect(SRC).toMatch(/removeEventListener\("pointerdown", onDown\)/);
  });
});
