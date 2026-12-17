import { describe, expect, it } from "vitest";

import { visibleNav } from "@/lib/nav";

describe("conversations", () => {
  it("is in the navigation for every role, after Community", () => {
    for (const role of ["owner", "viewer"]) {
      const segments = visibleNav(role).map((n) => n.segment);
      expect(segments.indexOf("conversations")).toBe(segments.indexOf("community") + 1);
    }
  });
});
