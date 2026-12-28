import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { translator } from "@/lib/i18n";
import { HI_PAGES, localizeNav } from "@/lib/i18n/nav";
import { NAV_GROUPS } from "@/lib/nav";
import { hrefFor, matchCount, matchPages, paletteLabels, shortcutLabel, step, toResults } from "@/lib/palette";

const base = "/o/org/b/brand";

describe("command palette", () => {
  it("leads each kind of record to the page that lists it", () => {
    expect(hrefFor(base, "product")).toBe(`${base}/catalog`);
    expect(hrefFor(base, "market")).toBe(`${base}/languages`);
    expect(hrefFor(base, "competitor")).toBe(`${base}/competitors`);
    expect(hrefFor(base, "fact")).toBe(`${base}/knowledge/facts`);
    expect(hrefFor(base, "document")).toBe(`${base}/knowledge`);
    const [result] = toResults(base, [
      { kind: "objective", id: "1", title: "Grow bookings", detail: null, status: "active" },
    ]);
    expect(result?.href).toBe(`${base}/objectives`);
  });

  it("matches pages on every word typed", () => {
    expect(matchPages(NAV, "")).toHaveLength(NAV.length);
    expect(matchPages(NAV, "pause").map((i) => i.label)).toEqual(["Pause"]);
    expect(matchPages(NAV, "brand guide").map((i) => i.label)).toEqual(["Brand guidelines"]);
    expect(matchPages(NAV, "nothing like this")).toEqual([]);
  });

  it("finds a page by its earlier name or a platform's term, after pages named by their label", () => {
    expect(matchPages(NAV, "integrations").map((i) => i.label)).toEqual(["Connected accounts"]);
    expect(matchPages(NAV, "autonomy").map((i) => i.label)).toEqual(["AI permissions"]);
    expect(matchPages(NAV, "audit log").map((i) => i.label)).toEqual(["Activity history"]);
    expect(matchPages(NAV, "objectives").map((i) => i.label)).toEqual(["Goals"]);
    // "Saved reports" is named by the word; Results is still found by its earlier name.
    expect(matchPages(NAV, "reports").map((i) => i.label)).toEqual(["Saved reports", "Results"]);
    expect(matchPages(NAV, "schedule").map((i) => i.label)).toEqual(["Scheduled tasks", "Calendar"]);
    expect(matchPages(NAV, "cron").map((i) => i.label)).toEqual(["Scheduled tasks"]);
    // Its own page first, then pages that only have the word in another name, in menu order.
    expect(matchPages(NAV, "competitor").map((i) => i.label)).toEqual(["Competitors", "Research"]);
    // A page named by its label comes before one that only has the word in another name,
    // though Approvals is higher in the menu.
    expect(matchPages(NAV, "review").map((i) => i.label)).toEqual(["Reviews", "Review Magnet", "Review steps", "Approvals", "Praise Posts"]);
  });

  it("puts the page named exactly what was typed first, then names that start with it", () => {
    // Enter opens the first option: "team" must open Team, not Team Megaphone or AI team.
    expect(matchPages(NAV, "team").map((i) => i.label)).toEqual(["Team", "Team Megaphone", "AI team"]);
    expect(matchPages(NAV, "Team ").map((i) => i.label)[0]).toBe("Team");
    expect(matchPages(NAV, "ai").map((i) => i.label).slice(0, 2)).toEqual(["AI search", "AI permissions"]);
    const hindi = localizeNav(NAV, NAV_GROUPS, "hi-IN").items;
    expect(matchPages(hindi, HI_PAGES.team ?? "").map((i) => i.segment)[0]).toBe("team");
  });

  it("leads every kind of record to a page in the menu", () => {
    const kinds = ["product", "market", "competitor", "audience", "objective", "claim", "document", "fact"] as const;
    for (const kind of kinds) {
      const segment = hrefFor(base, kind).slice(base.length + 1).split("/")[0];
      expect(NAV.some((item) => item.segment === segment), kind).toBe(true);
    }
  });

  it("says how many records match, in the person's language", () => {
    const en = paletteLabels(translator("en-IN"));
    expect([0, 1, 3].map((n) => matchCount(en, n, "goa"))).toEqual([
      "No records match “goa”.",
      "1 record matches “goa”.",
      "3 records match “goa”.",
    ]);
    const hi = paletteLabels(translator("hi-IN"));
    expect(matchCount(hi, 3, "goa")).toBe("“goa” से 3 रिकॉर्ड मिले।");
    // A page above matches: the line must not say nothing matched.
    expect(matchCount(en, 0, "stud", 1)).toBe("Only pages match “stud”, no records.");
    expect(matchCount(hi, 0, "stud", 1)).toBe("“stud” से सिर्फ़ पेज मिले, कोई रिकॉर्ड नहीं।");
    expect(hi.kinds.product).toBe("प्रोडक्ट");
    expect(hi.placeholder).not.toBe(en.placeholder);
    expect(en.min).toBe("Type 2 or more characters to search records.");
  });

  it("names the shortcut for the platform", () => {
    expect(shortcutLabel("MacIntel")).toBe("⌘K");
    expect(shortcutLabel("Win32")).toBe("Ctrl K");
  });

  it("moves the highlight with wrapping", () => {
    expect(step(-1, 3, 1)).toBe(0);
    expect(step(-1, 3, -1)).toBe(2);
    expect(step(2, 3, 1)).toBe(0);
    expect(step(0, 3, -1)).toBe(2);
    expect(step(0, 0, 1)).toBe(-1);
  });
});
