import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const shell = readFileSync(fileURLToPath(new URL("../components/app-shell.tsx", import.meta.url)), "utf8");

describe("app shell", () => {
  it("starts with a skip link to the page, before the menu and the top bar", () => {
    const skip = shell.indexOf('href="#main"');
    expect(skip).toBeGreaterThan(-1);
    expect(skip).toBeLessThan(shell.indexOf("<aside"));
    expect(shell).toMatch(/<main\s+id="main"\s+tabIndex=\{-1\}/);
  });

  it("caps the account menu's width, so a long business name is cut, not the menu stretched", () => {
    expect(shell).toMatch(/<DropdownMenuContent align="end" className="w-\d+">/);
  });
});
