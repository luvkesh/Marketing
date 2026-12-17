import { describe, expect, it } from "vitest";

import { GLOSSARY, glossaryEntry } from "@/lib/glossary";

describe("glossary", () => {
  it("explains each term in one plain sentence", () => {
    for (const [key, entry] of Object.entries(GLOSSARY)) {
      expect(entry.plain.length, key).toBeGreaterThan(0);
      expect(entry.term.length, key).toBeGreaterThan(0);
      expect(entry.explanation.endsWith("."), key).toBe(true);
      expect(entry.explanation.length, key).toBeLessThanOrEqual(120);
    }
  });

  it("finds an entry by term or KPI registry key", () => {
    expect(glossaryEntry("ctr")?.term).toBe("CTR (click-through rate)");
    expect(glossaryEntry("page_ctr")?.term).toBe("CTR (click-through rate)");
    expect(glossaryEntry("search_query_position")?.plain).toBe("Place in search results");
    expect(glossaryEntry("roas")?.plain).toBe("Sales for each unit spent on ads");
    expect(glossaryEntry("er_impressions")?.term).toBe("Engagement rate");
    expect(glossaryEntry("engaged_sessions")?.plain).toBe("Visits where people stayed");
    expect(glossaryEntry("no_such_term")).toBeUndefined();
  });
});
