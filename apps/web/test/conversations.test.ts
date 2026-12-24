import { describe, expect, it } from "vitest";

import { engagementLine, matchLine, matchReason, notConnectedLine, notYetLine, readLine, threadView } from "@/lib/conversations";
import { ROLE_PERMISSIONS } from "@/lib/roles";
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

  it("says a platform is not ready without the operator's set-up needs", () => {
    expect(notYetLine("Reddit")).toBe("Not available yet: AutoGrow X is finishing its link with Reddit.");
    expect(notYetLine("Reddit")).not.toMatch(/secret|key|approve/i);
  });
});

describe("the thread lists", () => {
  it("lists new, answered and set-aside threads", () => {
    expect(threadView(undefined)).toBe("new");
    expect(threadView("answered")).toBe("answered");
    expect(threadView("dismissed")).toBe("dismissed");
    expect(threadView("other")).toBe("new");
  });

  it("says how many of a read's threads are listed", () => {
    expect(readLine({ new: 13, known: 0 }, 6)).toBe(
      "Read: 13 new threads, 0 seen before. 6 threads from this community about your topics wait under New.",
    );
    // More waiting than this read saw (earlier reads): no "the others" that make no sense.
    expect(readLine({ new: 0, known: 22 }, 62)).toBe(
      "Read: 0 new threads, 22 seen before. 62 threads from this community about your topics wait under New.",
    );
    expect(readLine({ new: 3, known: 0 }, 0)).toBe("Read: 3 new threads, 0 seen before. None from this community is about your topics yet.");
    expect(readLine({ new: 1, known: 2 }, null)).toBe("Read: 1 new thread, 2 seen before.");
  });
});

describe("approving before an account is connected", () => {
  it("names the account and where to connect it", () => {
    expect(notConnectedLine("Reddit")).toBe("Connect your brand's Reddit account under Connected accounts first, then approve the reply.");
  });
});
