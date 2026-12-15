import { describe, expect, it } from "vitest";

import { holdsPage, pageMark, pageMarks, slugOf } from "@/lib/content-pages";

describe("content pages", () => {
  it("marks each entry with its newest page, a live page as verified", () => {
    const marks = pageMarks([
      { calendar_entry_id: "a", status: "published" },
      { calendar_entry_id: "a", status: "failed" },
      { calendar_entry_id: "b", status: "superseded" },
      { calendar_entry_id: "b", status: "in_review" },
      { calendar_entry_id: "c", status: "unknown" },
    ]);
    expect(marks.get("a")).toEqual({ label: "Page live, verified", tone: "success" });
    expect(marks.get("b")).toEqual({ label: "Page in review", tone: "info" });
    expect(marks.get("c")?.label).toBe("Page being checked");
    expect(pageMark("superseded")).toBeNull();
  });

  it("knows which changes still hold the content's page", () => {
    expect(["draft", "approved", "queued", "published"].map((status) => holdsPage({ status }))).toEqual([true, true, true, true]);
    expect(["rejected", "superseded", "failed", "rolled_back"].some((status) => holdsPage({ status }))).toBe(false);
  });

  it("makes the slug from the title as the API does", () => {
    expect(slugOf("Monsoon in the hills: where to go")).toBe("monsoon-in-the-hills-where-to-go");
    expect(slugOf("Café — Goa’s best 10")).toBe("cafe-goas-best-10");
    expect(slugOf("मानसून")).toBe("");
    const long = slugOf(Array(40).fill("hills").join(" "));
    expect(long.length).toBeLessThanOrEqual(100);
    expect(long.endsWith("-")).toBe(false);
  });
});
