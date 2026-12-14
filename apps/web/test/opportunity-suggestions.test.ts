import { describe, expect, it } from "vitest";

import { type Candidate, candidateSummary, suggestionTitle } from "@/lib/opportunity-suggestions";

const candidate = (index: number, status: Candidate["status"]): Candidate => ({
  index,
  topic: "Monsoon hill stations",
  description: "A guide for families.",
  risks: [],
  finding_ids: ["f1"],
  objective_ids: [],
  audience_segment_ids: [],
  issues: [],
  warnings: [],
  status,
  opportunity_id: status === "accepted" ? "o1" : null,
  decided_by: status === "pending" ? null : "u1",
  decided_at: status === "pending" ? null : "2026-12-14T00:00:00Z",
  note: null,
});

describe("candidateSummary", () => {
  it("says nothing until the agent has answered", () => {
    expect(candidateSummary({ status: "requested", candidates: [] })).toBe("");
    expect(candidateSummary({ status: "analysing", candidates: [] })).toBe("");
    expect(candidateSummary({ status: "failed", candidates: [] })).toBe("");
  });

  it("explains an answer without candidates", () => {
    expect(candidateSummary({ status: "answered", candidates: [] })).toBe(
      "No candidates: the findings did not support any.",
    );
  });

  it("counts the candidates still waiting for a person", () => {
    expect(candidateSummary({ status: "answered", candidates: [candidate(0, "pending")] })).toBe(
      "1 candidate, 1 waiting for a person",
    );
    expect(
      candidateSummary({ status: "answered", candidates: [candidate(0, "accepted"), candidate(1, "pending")] }),
    ).toBe("2 candidates, 1 waiting for a person");
    expect(
      candidateSummary({ status: "answered", candidates: [candidate(0, "accepted"), candidate(1, "rejected")] }),
    ).toBe("2 candidates, all decided");
  });
});

describe("suggestionTitle", () => {
  it("names the focus, or says all findings were used", () => {
    expect(suggestionTitle({ focus: "the monsoon" })).toBe("Opportunities about the monsoon");
    expect(suggestionTitle({ focus: null })).toBe("Opportunities from all findings");
  });
});
