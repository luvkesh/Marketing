import { describe, expect, it } from "vitest";

import { tickedLine } from "@/components/ticked-bar";
import { belowTheFold, landingHref } from "@/lib/land-on";

describe("landing on what the person asked for", () => {
  it("brings in a part that starts below the middle of the screen", () => {
    // The Ask chat under the page header on an iPhone SE (568px tall).
    expect(belowTheFold(447, 568)).toBe(true);
    // On a laptop it is already in view.
    expect(belowTheFold(320, 900)).toBe(false);
    expect(belowTheFold(100, 0)).toBe(false);
  });

  it("lands a filter link on the results, and a cleared one at the top", () => {
    expect(landingHref("/o/1/b/2/academy?q=whatsapp", "results")).toBe("/o/1/b/2/academy?q=whatsapp#results");
    expect(landingHref("/o/1/b/2/academy?tag=email#old", "results")).toBe("/o/1/b/2/academy?tag=email#results");
    expect(landingHref("/o/1/b/2/academy", "results")).toBe("/o/1/b/2/academy");
  });
});

describe("ticked bar", () => {
  it("counts the ticked rows in words", () => {
    expect(tickedLine(1, "contact", "contacts")).toBe("1 contact ticked");
    expect(tickedLine(12, "contact", "contacts")).toBe("12 contacts ticked");
  });
});
