import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { pageTitle } from "@/lib/page-title";

describe("pageTitle", () => {
  it("names a page by its menu label", () => {
    expect(pageTitle("/o/1/b/2/objectives", NAV)).toBe("Goals");
    expect(pageTitle("/o/1/b/2/calendar", NAV)).toBe("Calendar");
  });
  it("gives a page under another its parent's name", () => {
    expect(pageTitle("/o/1/b/2/studio/briefs/3", NAV)).toBe("Studio");
  });
  it("names a page outside the menu by its address", () => {
    expect(pageTitle("/o/1/b/2/not-in-menu", NAV)).toBe("Not in menu");
  });
  it("has no title outside a brand", () => {
    expect(pageTitle("/o/1", NAV)).toBeNull();
    expect(pageTitle("/", NAV)).toBeNull();
  });
});

describe("pageTitle for pages under another", () => {
  it("names a subpage with a heading of its own after that heading and its parent", () => {
    expect(pageTitle("/o/1/b/2/team/roles", NAV)).toBe("Roles and rights · Team");
    expect(pageTitle("/o/1/b/2/calendar/plans", NAV)).toBe("Monthly plans · Calendar");
  });
  it("keeps the parent's name for a record or a deeper page", () => {
    expect(pageTitle("/o/1/b/2/team/roles/extra", NAV)).toBe("Team");
    expect(pageTitle("/o/1/b/2/campaigns/creator", NAV)).toBe("Campaigns");
  });
});
