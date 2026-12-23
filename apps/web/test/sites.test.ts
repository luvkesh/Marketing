import { describe, expect, it } from "vitest";

import { ROLE_PERMISSIONS } from "@/lib/roles";
import { problemState } from "@/lib/form";
import { visibleNav } from "@/lib/nav";
import {
  CHANGE_STATUS,
  changeActions,
  changeKindLabel,
  changeStatusText,
  checkLabel,
  checksSummary,
  diffFields,
  findingField,
  patternWords,
  previewDocument,
  siteAddressProblem,
  zoneLines,
  zoneText,
  zoneWhy,
} from "@/lib/sites";

describe("site changes", () => {
  it("shows only the fields a change sets differently, in reading order", () => {
    const before = { title: "About us", body: "<p>Old</p>" };
    const after = { body: "<p>Old</p>", title: "About our team", meta_description: "Who plans your trips" };
    expect(diffFields(before, after)).toEqual([
      { field: "title", before: "About us", after: "About our team" },
      { field: "meta_description", before: "", after: "Who plans your trips" },
    ]);
    // A rollback empties a field the change had added.
    expect(diffFields({ title: "About our team", meta_description: "x" }, { title: "About us", meta_description: "" })).toEqual([
      { field: "title", before: "About our team", after: "About us" },
      { field: "meta_description", before: "x", after: "" },
    ]);
    // A new page has nothing before it.
    expect(diffFields(null, { title: "Offers", body: "<p>Hi</p>" }).map((d) => d.field)).toEqual(["title", "body"]);
  });

  it("builds a preview that escapes the title and keeps the body as written", () => {
    const doc = previewDocument({ title: "Fares <b>today</b>", body: "<p>Hill stations</p>", meta_title: "A & B" });
    expect(doc).toContain("<h1>Fares &lt;b&gt;today&lt;/b&gt;</h1>");
    expect(doc).toContain("<p>Hill stations</p>");
    expect(doc).toContain("Preview: A &amp; B");
    expect(doc.startsWith("<!doctype html>")).toBe(true);
  });

  it("shows the title once when the body opens with its own heading, in the theme's own colours", () => {
    const doc = previewDocument({ title: "About us", body: "<h1>About us</h1><p>Hi</p>" });
    expect(doc.match(/<h1>/g)).toHaveLength(1);
    // A different opening heading is the body's own: the title still shows above it.
    const other = previewDocument({ title: "About our team", body: "<h1>About us</h1><p>Hi</p>" });
    expect(other.match(/<h1>/g)).toHaveLength(2);
    expect(doc).not.toMatch(/#[0-9a-f]{3,6}\b/i);
    expect(doc).toContain("color-scheme:light dark");
  });

  it("names checks and the fields they flag in plain words", () => {
    expect(checkLabel("html_allowed")).toBe("Only allowed HTML");
    expect(checkLabel("meta_lengths")).toBe("Title and description length");
    expect(checkLabel("some_new_check")).toBe("Some new check");
    expect(findingField("meta_description")).toBe("Meta description");
    expect(findingField("body")).toBe("Body (HTML)");
    expect(findingField("body.img.alt")).toBe("Image description");
    expect(findingField("claim_ids[1]")).toBe("Claim 2");
  });

  it("offers each step to the roles that may take it, never review to the writer", () => {
    const me = "u1";
    const draft = { status: "draft" as const, kind: "update" as const, created_by: me };
    expect(changeActions(draft, ROLE_PERMISSIONS.marketer!, me).submit).toBe(true);
    expect(changeActions(draft, ROLE_PERMISSIONS.approver!, "u2").submit).toBe(false);
    const review = { ...draft, status: "in_review" as const };
    expect(changeActions(review, ROLE_PERMISSIONS.owner!, me).decide).toBe(false);
    expect(changeActions(review, ROLE_PERMISSIONS.approver!, "u2").decide).toBe(true);
    expect(changeActions(review, ROLE_PERMISSIONS.marketer!, "u2").decide).toBe(false);
    const approved = { ...draft, status: "approved" as const };
    expect(changeActions(approved, ROLE_PERMISSIONS.marketer!, me).publish).toBe(true);
    expect(changeActions(approved, ROLE_PERMISSIONS.approver!, "u2").publish).toBe(false);
    const published = { ...draft, status: "published" as const };
    expect(changeActions(published, ROLE_PERMISSIONS.marketer!, me).rollBack).toBe(true);
    expect(changeActions(published, ROLE_PERMISSIONS.viewer!, "u2").rollBack).toBe(false);
    expect(changeActions({ ...published, kind: "rollback" as const }, ROLE_PERMISSIONS.owner!, me).rollBack).toBe(false);
  });

  it("names every status and says where a change stands", () => {
    for (const status of Object.keys(CHANGE_STATUS) as (keyof typeof CHANGE_STATUS)[]) {
      expect(CHANGE_STATUS[status].label).not.toBe("");
      expect(changeStatusText({ status, reason: null, kind: "update" })).not.toBe("");
    }
    expect(changeStatusText({ status: "failed", reason: "The CMS refused it: stale", kind: "update" })).toBe(
      "The CMS refused it: stale",
    );
    expect(changeKindLabel({ kind: "rollback" })).toBe("Rollback");
  });

  it("says which zone protects a page", () => {
    expect(zoneText({ kind: "path", pattern: "**/cart/**", source: "default" })).toBe(
      "every page under /cart (always protected)",
    );
    expect(patternWords("/wp-admin/**")).toBe("every page under /wp-admin");
    expect(patternWords("**/*.js")).toBe("every .js file");
    expect(patternWords("**/privacy")).toBe("every page ending in /privacy");
    expect(patternWords("/robots.txt")).toBe("/robots.txt");
    expect(patternWords("/flights-*")).toBe("/flights-*");
    expect(zoneText({ kind: "resource", pattern: "theme", source: "platform" })).toBe("theme files (protected by the CMS)");
    // The reason and the zone read as two sentences, not a bracket inside a bracket.
    expect(zoneWhy({ kind: "path", pattern: "**/cart/**", source: "default", reason: "Cart pages hold orders in progress." })).toBe(
      `Cart pages hold orders in progress. It covers ${zoneText({ kind: "path", pattern: "**/cart/**", source: "default" })}.`,
    );
    expect(zoneWhy({ kind: "path", pattern: "**/x/**", source: "default", reason: "Ours" })).toMatch(/^Ours\. It covers /);
  });

  it("turns site problems into messages, naming the protecting zone", () => {
    const zone = problemState({
      type: "about:blank",
      title: "Checkout pages are never changed by the product.",
      status: 409,
      code: "protected_zone",
      detail: { zone: { kind: "path", pattern: "**/checkout/**", source: "default" } },
    });
    expect(zone.error).toBe("Checkout pages are never changed by the product.");
    expect(zone.details).toEqual(["Protected zone: **/checkout/**"]);
    const changed = problemState({ type: "about:blank", title: "x", status: 409, code: "page_changed" });
    expect(changed.error).toMatch(/^The page changed on the site since this was published/);
  });

  it("lists the Website page for every member", () => {
    for (const role of ["owner", "marketer", "viewer"]) {
      expect(visibleNav(ROLE_PERMISSIONS[role]!).map((n) => n.segment)).toContain("website");
    }
  });
});

describe("accounts a site can be changed through", () => {
  it("offers a connected website editor, never a page-speed or search-data account", async () => {
    const { editorAccounts } = await import("@/lib/sites");
    const connectors = [
      { platform: "simulated_wordpress", actions: ["website.content_update", "website.publish_new_page"] },
      { platform: "simulated_web_vitals", actions: [] },
      { platform: "google_search_console", actions: [] },
    ];
    const accounts = [
      { id: "a", platform: "simulated_wordpress", status: "connected" as const },
      { id: "b", platform: "simulated_web_vitals", status: "connected" as const },
      { id: "c", platform: "google_search_console", status: "connected" as const },
      { id: "d", platform: "simulated_wordpress", status: "revoked" as const },
    ];
    expect(editorAccounts(accounts, connectors).map((a) => a.id)).toEqual(["a"]);
  });
});

describe("the checks' overall result", () => {
  const qa = (outcome: string, ...checks: string[]) => ({ outcome, checks: checks.map((o) => ({ outcome: o })) });
  it("says a warning, in the warning colour, and opens the list", () => {
    expect(checksSummary(qa("passed", "passed", "warned"))).toEqual({
      label: "Passed with 1 warning",
      tone: "warning",
      open: true,
    });
    expect(checksSummary(qa("passed", "warned", "warned")).label).toBe("Passed with 2 warnings");
  });
  it("keeps a clean pass closed and a failure open", () => {
    expect(checksSummary(qa("passed", "passed"))).toEqual({ label: "Passed", tone: "success", open: false });
    expect(checksSummary(qa("failed", "failed", "warned"))).toEqual({ label: "Failed", tone: "danger", open: true });
  });
});

describe("the protected areas list", () => {
  it("names an area protected twice once, with both sources and reasons", () => {
    const zones = [
      { id: null, kind: "path" as const, pattern: "**/cart/**", source: "default" as const, reason: "Cart pages hold orders" },
      { id: null, kind: "path" as const, pattern: "/cart/**", source: "platform" as const, reason: "The CMS keeps it." },
      { id: null, kind: "path" as const, pattern: "**/privacy", source: "default" as const, reason: "Legal" },
      { id: "z1", kind: "path" as const, pattern: "/cart/**", source: "brand" as const, reason: "Ours" },
    ];
    const lines = zoneLines(zones);
    expect(lines.map((l) => [l.text, l.reason, l.zone?.id ?? null])).toEqual([
      ["every page under /cart (always protected, protected by the CMS)", "Cart pages hold orders. The CMS keeps it.", null],
      ["every page ending in /privacy (always protected)", "Legal.", null],
      ["every page under /cart (added by the brand)", "Ours.", "z1"],
    ]);
  });
});

describe("a new site's account and address", () => {
  it("refuses an address typed beside an editor account instead of dropping it", () => {
    expect(siteAddressProblem("acc", "https://typed.example")).toMatch(/^Leave the address empty/);
    expect(siteAddressProblem("acc", null)).toBeNull();
    expect(siteAddressProblem(null, "https://www.example.com")).toBeNull();
    expect(siteAddressProblem(null, "https://www.example.com/about")).toMatch(/^Write only the site's address/);
    expect(siteAddressProblem(null, null)).toMatch(/^Choose the website editor account/);
  });
});
