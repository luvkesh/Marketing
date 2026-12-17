import { describe, expect, it } from "vitest";

import { pagesLine, readReason, readsWithPages, sectionLabel, type SiteRead, working } from "@/lib/website";

const read = (status: SiteRead["status"], captured = 0): SiteRead =>
  ({ id: `${status}-${captured}`, status, pages: { requested: 0, captured, refused: 0, failed: 0 } }) as SiteRead;

describe("the brand's website", () => {
  it("counts a read's pages, leaving out the empty outcomes", () => {
    expect(pagesLine({ requested: 0, captured: 5, refused: 0, failed: 0 })).toBe("5 pages read");
    expect(pagesLine({ requested: 2, captured: 1, refused: 1, failed: 3 })).toBe("1 page read · 1 refused · 3 failed · 2 waiting");
  });

  it("offers only finished reads with a page for proposals", () => {
    const reads = [read("reading", 2), read("read", 0), read("read", 3), read("failed", 1)];
    expect(readsWithPages(reads).map((r) => r.id)).toEqual(["read-3"]);
  });

  it("refreshes while a read or a request is running", () => {
    expect(working([read("read", 1)], [])).toBe(false);
    expect(working([read("requested")], [])).toBe(true);
    expect(working([], [{ status: "drafting" } as never])).toBe(true);
    expect(working([], [{ status: "failed" } as never])).toBe(false);
  });

  it("says why a read failed in the words used for captures", () => {
    expect(readReason({ reason: "unknown_host", detail: "nowhere.test" })).toBe("There is no site with that name.");
    expect(readReason({ reason: "robots_unreachable", detail: "503" })).toBe(
      "The site's reading rules (robots.txt) could not be read, so the page was not fetched.",
    );
    expect(readReason({ reason: "something_new", detail: null })).toBe("The site could not be read.");
    expect(readReason({ reason: null, detail: null })).toBe("The site could not be read.");
  });

  it("names the sections a site can show", () => {
    expect(sectionLabel("tone_of_voice")).toBe("Tone of voice");
    expect(sectionLabel("competitor_differentiation")).toBe("Competitor differentiation");
    expect(sectionLabel("logos")).toBe("logos");
  });
});
