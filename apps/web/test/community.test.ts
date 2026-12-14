import { describe, expect, it } from "vitest";

import { categoryText, commentStatus } from "@/lib/community";

describe("community", () => {
  it("says who categorized a comment", () => {
    expect(categoryText({ status: "escalated", category: "escalate", categorized_by: "rule" })).toBe(
      "Escalate, by a rule",
    );
    expect(categoryText({ status: "handled", category: "spam", categorized_by: "person" })).toBe("Spam, by a person");
    expect(categoryText({ status: "new", category: null, categorized_by: null })).toBeNull();
  });

  it("names each status", () => {
    expect(commentStatus("escalated")).toEqual({ label: "Needs a person", tone: "danger" });
    expect(commentStatus("dismissed").label).toBe("Dismissed");
  });
});
