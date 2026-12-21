import { describe, expect, it } from "vitest";

import { type BrandScan, type SiteRead, changeLines, pageLabel, priceShown, readFailure, readProgress, pictureSrc, pictureState, scanState, wasKept } from "@/lib/website-scan";

const read = (status: SiteRead["status"], id = "r1"): SiteRead =>
  ({
    id,
    domain: "example.com",
    status,
    reason: null,
    pages: { captured: 3, refused: 1, failed: 0, requested: 6 },
  }) as unknown as SiteRead;

const scan = (over: Partial<BrandScan> = {}): BrandScan =>
  ({
    id: "s1",
    site_read_id: "r1",
    domain: "example.com",
    status: "scanned",
    changes: null,
    applied: {},
    found: { colors: [], fonts: [], logos: [], images: [], products: [], socials: [] },
    ...over,
  }) as unknown as BrandScan;

describe("website scan", () => {
  it("shows our own copy of a picture when there is one, else the site's", () => {
    const copied = scan({ picture_links: { "https://example.com/logo.png": "https://store.test/copy?sig=1" } });
    expect(pictureSrc(copied, "https://example.com/logo.png")).toBe("https://store.test/copy?sig=1");
    expect(pictureSrc(copied, "https://example.com/beach.jpg")).toBe("https://example.com/beach.jpg");
    expect(pictureSrc(scan(), "https://example.com/logo.png")).toBe("https://example.com/logo.png");
  });

  it("knows where the scan stands", () => {
    expect(scanState(null, null)).toBe("none");
    expect(scanState(read("reading"), null)).toBe("reading");
    // Read, but not scanned yet: still reading as far as the person is concerned.
    expect(scanState(read("read", "r2"), scan())).toBe("reading");
    expect(scanState(read("read"), scan())).toBe("ready");
    expect(scanState(read("failed"), scan())).toBe("failed");
    expect(scanState(read("read"), scan({ status: "failed" }))).toBe("unreadable");
    expect(scanState(null, scan())).toBe("ready");
  });

  it("says how far a read is and why one failed", () => {
    expect(readProgress(read("reading"))).toBe("Read 4 of 10 pages");
    const one = read("reading");
    one.pages = { ...one.pages, captured: 1, refused: 0, failed: 0, requested: 0 };
    expect(readProgress(one)).toBe("Read 1 of 1 page");
    expect(readFailure("robots_txt")).toMatch(/robots\.txt/);
    expect(readFailure(null)).toMatch(/Try again/);
  });

  it("lists what changed in plain words", () => {
    expect(changeLines(null)).toEqual([]);
    const lines = changeLines({
      tagline: { before: "Fly for less", after: "Fly smarter" },
      colors_added: [{ hex: "#0a7d3b", uses: 1, role: "theme" }],
      colors_removed: [],
      products_added: [],
      products_removed: [{} as never, {} as never],
      products_repriced: [{} as never],
    } as unknown as BrandScan["changes"]);
    expect(lines).toEqual([
      "Your tagline changed from “Fly for less” to “Fly smarter”.",
      "1 new colour.",
      "2 products no longer on the site.",
      "1 product has a new price.",
    ]);
  });

  it("shows prices in minor units exactly and short page names", () => {
    expect(priceShown({ price_minor: 2_499_900, currency: "INR" })).toBe("₹24,999.00");
    expect(priceShown({ price_minor: null, currency: "INR" })).toBe("No price shown");
    expect(pageLabel("https://www.example.com/", "example.com")).toBe("home page");
    expect(pageLabel("https://example.com/goa", "example.com")).toBe("/goa");
    expect(pageLabel("https://cdn.other.com/a.jpg", "example.com")).toBe("cdn.other.com/a.jpg");
  });

  it("knows what was kept, whatever the case", () => {
    const kept = scan({ applied: { colors: ["#e4002b"] } });
    expect(wasKept(kept, "colors", "#E4002B")).toBe(true);
    expect(wasKept(kept, "fonts", "Poppins")).toBe(false);
  });

  it("follows each picture's copy into the media library", () => {
    const kept = scan({
      applied: {
        media: [
          { url: "https://example.com/logo.png", status: "copied" },
          { url: "https://example.com/a.jpg", status: "requested" },
          { url: "https://example.com/b.jpg", status: "refused", reason: "not_an_image" },
        ],
      },
    });
    expect(pictureState(kept, "https://example.com/logo.png")).toBe("copied");
    expect(pictureState(kept, "https://example.com/a.jpg")).toBe("requested");
    expect(pictureState(kept, "https://example.com/b.jpg")).toBe("refused");
    expect(pictureState(kept, "https://example.com/c.jpg")).toBeNull();
    expect(pictureState(scan(), "https://example.com/a.jpg")).toBeNull();
  });
});
