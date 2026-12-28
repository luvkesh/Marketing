import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { waitingLabel } from "@/components/app-shell";
import { ROLE_PERMISSIONS } from "@/lib/roles";
import { groupOf, NAV, NAV_GROUPS, segmentOf, visibleNav } from "@/lib/nav";
import { cookieValue, isOpen, parseChoices } from "@/lib/nav-state";

const pages = fileURLToPath(new URL("../app/o/[org]/b/[brand]/", import.meta.url));

describe("navigation", () => {
  it("lists each page once, in a group that exists, with a page behind it", () => {
    const segments = NAV.map((i) => i.segment);
    expect(new Set(segments).size).toBe(segments.length);
    expect(new Set(NAV.map((i) => i.label)).size).toBe(NAV.length);
    for (const item of NAV) {
      expect(existsSync(`${pages}${item.segment}/page.tsx`), item.segment).toBe(true);
      if (item.group) expect(NAV_GROUPS.map((g) => g.id)).toContain(item.group);
      else expect(item.icon, item.segment).toBeDefined();
    }
    for (const group of NAV_GROUPS) {
      expect(NAV.some((i) => i.group === group.id), group.id).toBe(true);
    }
  });

  it("keeps Home, The Daily Grow, Approvals, Ask and the Academy at the top and everything else in a group", () => {
    expect(NAV.filter((i) => !i.group).map((i) => i.segment)).toEqual(["home", "daily", "approvals", "ask", "academy"]);
  });

  it("uses plain words, keeping the earlier names for search", () => {
    const label = (segment: string) => NAV.find((i) => i.segment === segment);
    expect(label("integrations")?.label).toBe("Connected accounts");
    expect(label("integrations")?.aliases).toContain("integrations");
    expect(label("autonomy")?.label).toBe("AI permissions");
    expect(label("audit")?.aliases).toContain("audit log");
    // Another name never repeats a page's label, so search never sends one word two ways.
    const labels = new Set(NAV.map((i) => i.label.toLowerCase()));
    for (const item of NAV) {
      for (const alias of item.aliases ?? []) expect(labels.has(alias), `${item.segment}: ${alias}`).toBe(false);
    }
  });

  it("shows pages by role", () => {
    expect(visibleNav(ROLE_PERMISSIONS["viewer"]!).map((i) => i.segment)).not.toContain("contacts");
    expect(visibleNav(ROLE_PERMISSIONS["owner"]!).map((i) => i.segment)).toContain("export");
    expect(visibleNav(ROLE_PERMISSIONS["marketer"]!).map((i) => i.segment)).not.toContain("audit");
    expect(visibleNav(ROLE_PERMISSIONS["approver"]!).map((i) => i.segment)).toContain("audit");
  });

  it("shows an own role the pages its rights open, and no others", () => {
    const segments = visibleNav(new Set(["org.read", "brand.read", "audit.read", "contacts.read"])).map((i) => i.segment);
    expect(segments).toEqual(expect.arrayContaining(["audit", "contacts", "leads"]));
    expect(segments).not.toContain("export");
  });

  it("finds the page and group of a path", () => {
    const base = "/o/1/b/2";
    expect(segmentOf("/o/1/b/2/research/questions", base)).toBe("research");
    expect(segmentOf("/o/1/b/2", base)).toBeUndefined();
    expect(segmentOf("/o/1/b/22/home", base)).toBeUndefined();
    expect(groupOf("research")).toBe("create");
    expect(groupOf("home")).toBeUndefined();
    expect(groupOf("schedules")).toBe("plan");
    expect(groupOf("reports")).toBe("results");
  });

  it("opens the current page's group unless the person closed it, and keeps their choices", () => {
    expect(isOpen({}, "plan", "plan")).toBe(true);
    expect(isOpen({}, "create", "plan")).toBe(false);
    expect(isOpen({ create: true }, "create", "plan")).toBe(true);
    expect(isOpen({ plan: false }, "plan", "plan")).toBe(false);
    expect(parseChoices('{"plan":true,"create":false,"bad":"x"}')).toEqual({ plan: true, create: false });
    expect(parseChoices("not json")).toEqual({});
    expect(parseChoices("[1]")).toEqual({});
  });

  it("reads the menu's preferences cookie, decoded, and nothing else", () => {
    const stored = encodeURIComponent('{"plan":true}');
    const cookies = `other=1; mos.nav.groups=${stored}; mos.nav.compact=1`;
    expect(cookieValue(cookies, "mos.nav.groups")).toBe('{"plan":true}');
    expect(cookieValue(cookies, "mos.nav.compact")).toBe("1");
    expect(cookieValue(cookies, "mos.nav")).toBe("");
    expect(cookieValue("", "mos.nav.groups")).toBe("");
    expect(cookieValue("mos.nav.groups=%E0%A4%A", "mos.nav.groups")).toBe("");
    expect(parseChoices("")).toEqual({});
  });

  it("counts approvals waiting for the top bar", () => {
    expect(waitingLabel(null)).toBeNull();
    expect(waitingLabel(0)).toBeNull();
    expect(waitingLabel(3)).toBe("3");
    expect(waitingLabel(100)).toBe("99+");
  });
});
