import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BusinessMark } from "@/components/business-mark";
import { MARK_HUES, markHue } from "@/lib/business-mark";

describe("business mark colours", () => {
  it("gives a business the same colour every time, within the library's colours", () => {
    const id = "01a29413-5368-7a9c-bde5-5394988675a0";
    expect(markHue(id)).toBe(markHue(id));
    const seen = new Set(
      Array.from({ length: 200 }, (_, i) => markHue(`01a29413-5368-7a9c-bde5-${String(i).padStart(12, "0")}`)),
    );
    for (const hue of seen) expect(hue >= 0 && hue < MARK_HUES).toBe(true);
    // Different businesses get different colours, not one for all.
    expect(seen.size).toBe(MARK_HUES);
  });

  it("the library defines every colour", () => {
    const css = readFileSync(fileURLToPath(new URL("../../../packages/ui/src/css/app.css", import.meta.url)), "utf8");
    for (let hue = 0; hue < MARK_HUES; hue++) expect(css).toContain(`.mos-business-mark[data-hue="${hue}"]`);
  });

  it("shows the coloured letter while the logo loads, never an empty tile", () => {
    const html = renderToStaticMarkup(createElement(BusinessMark, { id: "b1", name: "pocket Co", logo: "/o/b1/logo" }));
    expect(html).toContain(">P<");
    expect(html).toContain(`data-hue="${markHue("b1")}"`);
    expect(html).not.toContain("mos-business-mark-logo");
    // The logo waits hidden, and loads at once (the menu that shows it is already open).
    expect(html).toMatch(/<img[^>]*hidden/);
    expect(html).not.toContain("lazy");
  });
});
