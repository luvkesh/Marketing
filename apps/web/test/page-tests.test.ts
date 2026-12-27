import { describe, expect, it } from "vitest";

import { conclusionText, nextVariantName, points, slugFrom, testStatus, variantChangeLabel, variantClosed, variantSlug } from "@/lib/page-tests";

describe("page tests", () => {
  it("names statuses and results in plain words", () => {
    expect(testStatus("draft").label).toBe("Getting ready");
    expect(conclusionText("inconclusive")).toBe("Too early to say.");
    expect(conclusionText("other")).toBe("other");
  });

  it("makes a slug for the new page", () => {
    expect(slugFrom("B", "about")).toBe("about-b");
    expect(slugFrom("New headline!", "/offers")).toBe("offers-new-headline");
  });

  it("defaults a version's address to the last path segment, free across tests", () => {
    expect(variantSlug("B", "/blog/monsoon-getaways", [])).toBe("monsoon-getaways-b");
    expect(variantSlug("B", "/", [])).toBe("home-b");
    expect(variantSlug("B", "/blog/monsoon-getaways", ["/blog/monsoon-getaways-b"])).toBe("monsoon-getaways-b-2");
    expect(variantSlug("B", "/about", ["/about-b", "/about-b-2"])).toBe("about-b-3");
  });

  it("knows a version that can never go live", () => {
    expect(variantClosed("superseded")).toBe(true);
    expect(variantClosed("rejected")).toBe(true);
    expect(variantClosed("draft")).toBe(false);
  });

  it("picks a version name not in use yet", () => {
    expect(nextVariantName([])).toBe("B");
    expect(nextVariantName(["B"])).toBe("C");
    expect(nextVariantName(["C"])).toBe("B");
    expect(nextVariantName(["B", "c"])).toBe("D");
  });

  it("names a version's change as the Website page does", () => {
    expect(variantChangeLabel("in_review")).toBe("In review");
    expect(variantChangeLabel("awaiting_approval")).toBe("Waiting for approval");
    expect(variantChangeLabel("published")).toBe("Live");
    expect(variantChangeLabel("odd")).toBe("Checking");
  });

  it("shows differences in points with a sign", () => {
    expect(points(1.234)).toBe("+1.23 points");
    expect(points(-0.5)).toBe("-0.5 points");
    expect(points(null)).toBeNull();
  });
});
