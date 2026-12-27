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
  newPageMissing,
  pageKindLabel,
  pageKindOption,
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
    const passed = { stage: "submit", outcome: "passed" as const, checks: [], registry: [], at: "2026-12-22T00:00:00Z" };
    const draft = { status: "draft" as const, kind: "update" as const, created_by: me, qa: passed };
    expect(changeActions(draft, ROLE_PERMISSIONS.marketer!, me).submit).toBe(true);
    expect(changeActions(draft, ROLE_PERMISSIONS.approver!, "u2").submit).toBe(false);
    const review = { ...draft, status: "in_review" as const };
    expect(changeActions(review, ROLE_PERMISSIONS.owner!, me).decide).toBe(false);
    expect(changeActions(review, ROLE_PERMISSIONS.approver!, "u2").decide).toBe(true);
    expect(changeActions(review, ROLE_PERMISSIONS.marketer!, "u2").decide).toBe(false);
    expect(changeActions(review, ROLE_PERMISSIONS.approver!, "u2").approve).toBe(true);
    expect(changeActions(review, ROLE_PERMISSIONS.marketer!, me).redraft).toBe(false);
    // Failed checks: no Approve (the API refuses it), Reject stays, and the writer edits it again.
    const failed = { ...review, qa: { ...passed, outcome: "failed" as const } };
    expect(changeActions(failed, ROLE_PERMISSIONS.approver!, "u2")).toMatchObject({ decide: true, approve: false });
    expect(changeActions(failed, ROLE_PERMISSIONS.marketer!, me).redraft).toBe(true);
    expect(changeActions(failed, ROLE_PERMISSIONS.viewer!, "u2").redraft).toBe(false);
    expect(changeActions({ ...review, qa: null }, ROLE_PERMISSIONS.owner!, "u2").approve).toBe(false);
    expect(changeStatusText({ ...failed, reason: null })).toMatch(/checks failed.*Edit it and check again/);
    expect(changeStatusText({ ...review, reason: null })).toMatch(/^Waiting for a person/);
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
      expect(changeStatusText({ status, reason: null, kind: "update", qa: null })).not.toBe("");
    }
    expect(changeStatusText({ status: "failed", reason: "The CMS refused it: stale", kind: "update", qa: null })).toBe(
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
    expect(zone.details).toEqual(["It covers **/checkout/**."]);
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

  it("says in words what a new page still needs, rather than the browser's bubble", () => {
    expect(newPageMissing({ title: "Goa flights", body: "<p>Hi</p>" })).toBeNull();
    expect(newPageMissing({ title: "Goa flights", body: "  " })).toMatch(/needs a body/);
    expect(newPageMissing({ body: "<p>Hi</p>" })).toMatch(/needs a title\./);
    expect(newPageMissing({})).toMatch(/title and a body/);
  });
});

describe("who a change in review waits for", () => {
  it("names the teammates who may approve it, or says nobody else can", async () => {
    const { changeReviewers, ownReviewText, reviewsWaiting } = await import("@/lib/sites");
    const members = [
      { user_id: "me", email: "me@x", role: "marketer", status: "active", brand_ids: null },
      { user_id: "o", name: "Asha", email: "o@x", role: "owner", status: "active", brand_ids: null },
      { user_id: "m", email: "m@x", role: "marketer", status: "active", brand_ids: null },
      { user_id: "gone", email: "g@x", role: "admin", status: "revoked", brand_ids: null },
      { user_id: "other", email: "x@x", role: "approver", status: "active", brand_ids: ["b2"] },
    ];
    const reviewers = changeReviewers(members, "b1", "me");
    expect(reviewers.map((m) => m.user_id)).toEqual(["o"]);
    expect(ownReviewText(reviewers)).toEqual({ text: "You wrote it, so it waits for Asha to approve or reject it.", invite: false });
    expect(ownReviewText(changeReviewers(members, "b1", "o")).invite).toBe(true);
    // Home and Approvals: a reviewer gets others' changes, and their own are counted apart.
    const row = (by: string, outcome = "passed") => ({
      site: { id: "s", name: "Main" },
      change: { created_by: by, kind: "page_edit", qa: { outcome } } as never,
    });
    expect(reviewsWaiting([row("me"), row("m")], ROLE_PERMISSIONS.owner!, "me")).toMatchObject({ yours: 1 });
    expect(reviewsWaiting([row("me"), row("m")], ROLE_PERMISSIONS.owner!, "me").forYou).toHaveLength(1);
    expect(reviewsWaiting([row("m")], ROLE_PERMISSIONS.marketer!, "me").forYou).toHaveLength(0);
    // A change whose checks failed waits for its writer, not for anyone's yes (w1-7).
    expect(reviewsWaiting([row("m", "failed")], ROLE_PERMISSIONS.owner!, "me")).toEqual({ forYou: [], yours: 0, toFix: [] });
    const writer = reviewsWaiting([row("me", "failed"), row("me")], ROLE_PERMISSIONS.marketer!, "me");
    expect([writer.yours, writer.toFix.length]).toEqual([1, 1]);
  });
});

describe("website words, round three", () => {
  it("names page kinds in plain words, never the editor's code", () => {
    expect(pageKindLabel("post")).toBe("Blog post");
    expect(pageKindLabel("page")).toBe("Page");
    expect(pageKindLabel("landing_page")).toBe("Landing page");
    expect(pageKindOption("post", "/blog/{slug}")).toBe("Blog post, at /blog/…");
    expect(pageKindOption("page", undefined)).toBe("Page, at /…");
  });

  it("gives the API's own reason for a protected area it refuses", () => {
    const whole = { status: 422, code: "invalid_zone", title: "that pattern protects the whole site; name the pages" };
    const chars = { status: 422, code: "invalid_zone", title: "use letters, digits, - . _ ~ and * in a pattern" };
    expect(problemState(whole).error).toMatch(/whole site/i);
    expect(problemState(chars).error).toMatch(/letters, digits/i);
    expect(problemState(whole).error).not.toMatch(/Start the path with/);
  });

  it("says a published change shows in the website editor", () => {
    const text = changeStatusText({ status: "published", kind: "update", reason: null } as never);
    expect(text).toContain("website editor");
    expect(text).not.toContain("CMS");
  });
});
