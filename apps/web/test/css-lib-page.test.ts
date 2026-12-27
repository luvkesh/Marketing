import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const PAGE = readFileSync(join(__dirname, "..", "app", "css-lib", "page.tsx"), "utf8");

describe("/css-lib on a phone (t1-9)", () => {
  it("keeps every demo button's label short enough for a 393 px screen (buttons do not wrap)", () => {
    const labels = [...PAGE.matchAll(/<Button[^>]*>([^<{]+)<\/Button>/g)].map((m) => (m[1] ?? "").trim());
    expect(labels.length).toBeGreaterThan(5);
    // About 30 characters of 15 px text fit in a Button on a 393 px phone inside the page's card.
    for (const label of labels) expect(label.length, label).toBeLessThanOrEqual(30);
  });
});
