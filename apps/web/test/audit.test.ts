import { describe, expect, it } from "vitest";

import { type AuditIssue, type SiteAudit, auditSummary, countBySeverity, draftPage, kindLabel, samePath } from "@/lib/audit";

function issue(kind: string, path: string, severity: AuditIssue["severity"] = "medium"): AuditIssue {
  return {
    id: `${kind}-${path}`,
    kind,
    severity,
    status: "open",
    url: `https://example.test${path}`,
    path,
    subject: null,
    detail: "",
    first_audit_id: "a",
    last_audit_id: "a",
    fixed_audit_id: null,
    fixed_at: null,
    created_at: "2026-12-14T10:00:00Z",
  };
}

const pages = [
  { ref: "1", path: "/about/", kind: "page", protected: false },
  { ref: "2", path: "/cart", kind: "page", protected: true },
  { ref: "3", path: "/blog/monsoon", kind: "post", protected: false },
];

describe("audit", () => {
  it("names every kind, and says something for one it does not know", () => {
    expect(kindLabel("broken_link")).toBe("Broken link");
    expect(kindLabel("something_new")).toBe("something new");
  });

  it("compares paths as the CMS and a read may each write them", () => {
    expect(samePath("/About/")).toBe("/about");
    expect(samePath("/")).toBe("/");
    expect(samePath("")).toBe("/");
  });

  it("drafts a fix only on a page the product may change, for an issue a page change fixes", () => {
    const writable = new Set(["page"]);
    expect(draftPage(issue("missing_description", "/about"), pages, writable)?.ref).toBe("1");
    expect(draftPage(issue("missing_title", "/cart"), pages, writable)).toBeNull();
    expect(draftPage(issue("missing_title", "/blog/monsoon"), pages, writable)).toBeNull();
    expect(draftPage(issue("http_error", "/about"), pages, writable)).toBeNull();
    expect(draftPage(issue("missing_title", "/elsewhere"), pages, writable)).toBeNull();
  });

  it("sums up an audit and counts open issues by severity", () => {
    const audit = { pages_audited: 1, pages_unread: 0, found: 1, opened: 1, fixed: 0 } as SiteAudit;
    expect(auditSummary(audit)).toBe("1 page checked; 1 issue (1 new, 0 fixed since the read before).");
    // The first read has nothing before it to compare with.
    expect(auditSummary({ ...audit, found: 3, opened: 3 }, true)).toBe("1 page checked; 3 issues.");
    const more = { pages_audited: 4, pages_unread: 2, found: 7, opened: 2, fixed: 3 } as SiteAudit;
    expect(auditSummary(more)).toBe("4 pages checked, 2 not checked; 7 issues (2 new, 3 fixed since the read before).");
    expect(countBySeverity([issue("a", "/", "high"), issue("b", "/", "low"), issue("c", "/", "high")])).toEqual({
      high: 2,
      medium: 0,
      low: 1,
    });
  });
});
