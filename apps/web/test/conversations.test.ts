import { describe, expect, it } from "vitest";

import { ROLE_PERMISSIONS } from "@/lib/roles";
import { engagementLine, matchLine, matchReason, missingNote } from "@/lib/conversations";
import { visibleNav } from "@/lib/nav";

describe("conversations", () => {
  it("is in the navigation for every role, after Community", () => {
    for (const role of ["owner", "viewer"]) {
      const segments = visibleNav(ROLE_PERMISSIONS[role]!).map((n) => n.segment);
      expect(segments.indexOf("conversations")).toBe(segments.indexOf("community") + 1);
    }
  });
});

describe("community threads in plain words", () => {
  it("says why a thread was found without the product's codes", () => {
    expect(matchLine(["term:visa", "product:Goa flights", "category:beaches"])).toBe(
      "mentions “visa”, names your product “Goa flights”, is about “beaches”",
    );
    expect(matchLine([])).toBe("no topic");
    expect(matchReason("something else")).toBe("something else");
  });

  it("counts what the platform counts in its own words", () => {
    expect(engagementLine({ score: 11, comments: 33 })).toBe("11 points · 33 comments");
    expect(engagementLine({ score: 1, comments: 1, up_votes: 1200 })).toBe("1 point · 1 comment · 1,200 up votes");
    expect(engagementLine({})).toBe("");
  });

  it("leaves internal decision numbers out of what a platform still needs", () => {
    expect(missingNote("a web search API and its key (open decision OD-04)")).toBe("a web search API and its key");
    expect(missingNote("no reader built yet")).toBe("no reader built yet");
  });
});
