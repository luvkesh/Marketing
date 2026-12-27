import { describe, expect, it } from "vitest";

import { ROLE_PERMISSIONS } from "@/lib/roles";
import { visibleNav } from "@/lib/nav";
import {
  bestAllowed,
  byTopic,
  captureReason,
  citationsFrom,
  day,
  type Finding,
  percent,
  recordedBy,
  relevanceValue,
  retrievedAt,
  snapshotHref,
  type Source,
  sourceHref,
} from "@/lib/research";

const source = (over: Partial<Source> = {}): Source => ({
  id: "s1",
  kind: "reference",
  title: "Travel report",
  url: "https://example.test/report",
  publisher: "Example Research",
  retrieved_at: "2026-12-10T00:00:00Z",
  content_hash: null,
  excerpt: null,
  knowledge_document_id: null,
  metric_calculation_id: null,
  search_query_report_id: null,
  data_realm: "live",
  created_at: "2026-12-10T00:00:00Z",
  max_grade: "C",
  has_snapshot: false,
  ...over,
});

const finding = (id: string, topic: string, relevance: string, created_at: string): Finding => ({
  id,
  topic,
  summary: id,
  relevance,
  evidence_grade: "C",
  status: "active",
  archive_reason: null,
  archived_at: null,
  proposed_by_execution_id: null,
  created_at,
  created_by_type: "user",
  data_realm: "live",
  sources: [],
});

describe("research", () => {
  it("names who recorded a finding: you, a name, or a person (no team implied)", () => {
    const names = { u2: "Asha" };
    expect(recordedBy({ created_by_type: "agent", created_by_id: null }, "u1", names)).toBe("the AI researcher");
    expect(recordedBy({ created_by_type: "user", created_by_id: "u1" }, "u1", names)).toBe("you");
    expect(recordedBy({ created_by_type: "user", created_by_id: "u2" }, "u1", names)).toBe("Asha");
    expect(recordedBy({ created_by_type: "user", created_by_id: "u3" }, "u1", names)).toBe("a person");
    expect(recordedBy({ created_by_type: "user" }, "u1", {})).toBe("a person");
  });

  it("is in the navigation for every role", () => {
    for (const role of ["owner", "admin", "marketer", "approver", "analyst", "viewer"]) {
      expect(visibleNav(ROLE_PERMISSIONS[role]!).map((n) => n.segment)).toContain("research");
    }
  });

  it("groups findings by topic, most relevant then newest first", () => {
    const groups = byTopic([
      finding("old", "pricing", "0.50", "2026-12-01T00:00:00Z"),
      finding("demand", "Demand", "0.90", "2026-12-02T00:00:00Z"),
      finding("new", "pricing", "0.50", "2026-12-05T00:00:00Z"),
      finding("top", "pricing", "0.80", "2026-11-01T00:00:00Z"),
    ]);
    expect(groups.map(([t]) => t)).toEqual(["Demand", "pricing"]);
    expect(groups[1]![1].map((f) => f.id)).toEqual(["top", "new", "old"]);
  });

  it("allows the strongest grade among the sources", () => {
    expect(bestAllowed([])).toBeNull();
    expect(bestAllowed([{ max_grade: "C" }, { max_grade: "D" }])).toBe("C");
    expect(bestAllowed([{ max_grade: "C" }, { max_grade: "A" }, { max_grade: "B" }])).toBe("A");
  });

  it("reads relevance as a percentage", () => {
    expect(relevanceValue("80")).toBe("0.80");
    expect(relevanceValue(" 7 % ")).toBe("0.07");
    expect(relevanceValue("100")).toBe("1.00");
    expect(relevanceValue("0")).toBe("0.00");
    expect(relevanceValue("66.6")).toBe("0.67");
    expect(relevanceValue("101")).toBeNull();
    expect(relevanceValue("-5")).toBeNull();
    expect(relevanceValue("")).toBeNull();
    expect(relevanceValue("lots")).toBeNull();
    expect(percent("0.80")).toBe("80%");
    expect(percent("0.07")).toBe("7%");
  });

  it("never sends a retrieval date ahead of now for today", () => {
    const now = new Date("2026-12-14T20:30:00Z"); // 02:00 on 15 December in India
    expect(retrievedAt("2026-12-14", now)).toBe("2026-12-14T00:00:00.000Z");
    expect(retrievedAt("2026-12-15", now)).toBe(now.toISOString());
    // Further ahead is passed on for the API to refuse.
    expect(retrievedAt("2026-12-17", now)).toBe("2026-12-17T00:00:00.000Z");
    expect(retrievedAt("", now)).toBeNull();
    expect(retrievedAt("14/12/2026", now)).toBeNull();
    expect(retrievedAt("2026-13-01", now)).toBeNull();
  });

  it("collects ticked sources once each, with their page and quote", () => {
    const form = new FormData();
    form.append("source", "a");
    form.append("source", "b");
    form.append("source", "a");
    form.append("locator-a", " p. 12 ");
    form.append("quote-a", "Bookings rose.");
    form.append("locator-b", "  ");
    form.append("locator-c", "ignored: not ticked");
    expect(citationsFrom(form)).toEqual([
      { source_id: "a", locator: "p. 12", quote: "Bookings rose." },
      { source_id: "b" },
    ]);
    expect(citationsFrom(new FormData())).toEqual([]);
  });

  it("links each kind of source to where it can be opened", () => {
    const base = "/o/o1/b/b1";
    expect(sourceHref(source(), base)).toBe("https://example.test/report");
    expect(sourceHref(source({ url: null }), base)).toBeNull();
    expect(sourceHref(source({ url: "javascript:alert(1)" }), base)).toBeNull();
    expect(sourceHref(source({ kind: "knowledge_document", url: null, knowledge_document_id: "d1" }), base)).toBe(
      "/o/o1/b/b1/knowledge/documents/d1/download",
    );
    expect(sourceHref(source({ kind: "metric_calculation", url: null, metric_calculation_id: "c1" }), base)).toBe(
      "/o/o1/b/b1/analytics?calculation=c1",
    );
  });

  it("links web pages to the page and, once captured, to the snapshot", () => {
    const base = "/o/o1/b/b1";
    const page = source({ id: "s9", kind: "web_page", url: "https://news.example/monsoon", has_snapshot: true });
    expect(sourceHref(page, base)).toBe("https://news.example/monsoon");
    expect(snapshotHref(page, base)).toBe("/o/o1/b/b1/research/sources/s9/snapshot");
    expect(snapshotHref(source(), base)).toBeNull();
    expect(sourceHref(source({ kind: "web_page", url: "ftp://news.example/a" }), base)).toBeNull();
  });

  it("explains why a page was not captured", () => {
    expect(captureReason("robots_txt")).toBe("The site's reading rules (robots.txt) do not allow this page to be read.");
    expect(captureReason("http_status", "404")).toBe("The site answered with an error (status 404).");
    expect(captureReason("http_status")).toBe("The site answered with an error.");
    expect(captureReason("something_new")).toBe("The page could not be captured.");
    expect(captureReason(null)).toBe("The page could not be captured.");
    expect(captureReason("")).toBe("The page could not be captured.");
  });

  it("shows days in India's time zone", () => {
    expect(day("2026-12-14T20:30:00Z", "Asia/Kolkata")).toBe("15 Dec 2026");
    // t4-07: a finding recorded at 20:00 in New York is that day there, not the next.
    expect(day("2026-12-15T01:00:00Z", "America/New_York")).toBe("14 Dec 2026");
  });
});
