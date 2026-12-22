import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { KPI_WORDS } from "@/lib/kpi-names";

import { EVIDENCE_LABEL, before, evidenceByRef, fieldLabel, proposalSummary, type SeoProposal, type SeoSuggestion } from "@/lib/seo";

function proposal(status: SeoProposal["status"]): SeoProposal {
  return {
    page_ref: "1",
    path: "/about",
    fields: [{ name: "meta_description", value: "Who we are.", before: "" }],
    evidence: ["issue:a"],
    rationale: "No description.",
    confidence: "medium",
    issues: [],
    warnings: [],
    status,
  };
}

function suggestion(status: SeoSuggestion["status"], proposals: SeoProposal[], pages = 2): SeoSuggestion {
  return {
    id: "s",
    site_id: "site",
    status,
    requested_by: "u",
    pages: Array.from({ length: pages }, (_, n) => ({
      ref: String(n),
      path: `/p${n}`,
      kind: "page",
      fields: [],
      evidence: [{ ref: `issue:${n}`, kind: "audit_issue", text: `Issue ${n}` }],
    })),
    site_evidence: [{ ref: "query:1", kind: "query", text: "A query" }],
    agent_execution_id: null,
    gaps: [],
    confidence: null,
    proposals,
    reason: null,
    data_realm: "demo",
    created_at: "2026-12-15T10:00:00Z",
    finished_at: null,
  };
}

describe("SEO proposals", () => {
  it("says how many pages were looked at and how many proposals wait", () => {
    expect(proposalSummary(suggestion("analysing", []))).toBe("2 pages looked at.");
    expect(proposalSummary(suggestion("answered", [], 1))).toBe(
      "1 page looked at; no suggestions: nothing in the evidence called for a change.",
    );
    expect(proposalSummary(suggestion("answered", [proposal("pending"), proposal("accepted")]))).toBe(
      "2 pages looked at; 2 suggestions, 1 waiting for a person.",
    );
    expect(proposalSummary(suggestion("answered", [proposal("rejected")]))).toBe(
      "2 pages looked at; 1 suggestion, all decided.",
    );
  });

  it("finds the evidence a proposal cites, the page's or the site's", () => {
    const found = evidenceByRef(suggestion("answered", []));
    expect([...found.keys()].sort()).toEqual(["issue:0", "issue:1", "query:1"]);
    expect(found.get("query:1")?.text).toBe("A query");
  });

  it("names fields and empty values in words", () => {
    expect(fieldLabel("meta_description")).toBe("Search result description");
    expect(fieldLabel("other")).toBe("other");
    expect(before("  ")).toBe("(empty)");
    expect(before("Home")).toBe("Home");
  });
});

describe("the evidence's labels", () => {
  it("do not call an Analytics account's numbers Google search numbers", () => {
    // The kind covers Search Console and Analytics accounts alike; the text names which.
    expect(EVIDENCE_LABEL.search).toBe("Page numbers");
    expect(EVIDENCE_LABEL.query).toBe("Google search");
  });
});

describe("the page numbers an SEO request is given", () => {
  it("use the names the change page shows", () => {
    const source = readFileSync(join(__dirname, "../../api/src/mos/website/seo.py"), "utf8");
    const start = source.indexOf("PLAIN_NAMES: Final");
    const block = source.slice(start, source.indexOf("}", start));
    const pairs = [...block.matchAll(/"([a-z_]+)": "([^"]+)"/g)];
    expect(pairs.length).toBe(7);
    for (const [, key = "", name] of pairs) expect(name).toBe(KPI_WORDS[key]?.plain);
  });
});
