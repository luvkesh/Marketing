import { describe, expect, it } from "vitest";

import { chosenSources, type Proposal, proposalSummary, questionStatus } from "@/lib/research-questions";

const proposal = (index: number, status: Proposal["status"]): Proposal => ({
  index,
  topic: "Monsoon travel",
  summary: "Bookings dip in July.",
  evidence_grade: "C",
  relevance: 80,
  citations: [],
  issues: [],
  status,
  finding_id: status === "accepted" ? "f1" : null,
  decided_by: status === "pending" ? null : "u1",
  decided_at: status === "pending" ? null : "2026-12-14T00:00:00Z",
  note: null,
});

describe("proposalSummary", () => {
  it("says nothing until the agent has answered", () => {
    expect(proposalSummary({ status: "requested", proposals: [] })).toBe("");
    expect(proposalSummary({ status: "researching", proposals: [] })).toBe("");
    expect(proposalSummary({ status: "failed", proposals: [] })).toBe("");
  });

  it("explains an answer without findings", () => {
    expect(proposalSummary({ status: "answered", proposals: [] })).toBe(
      "No findings proposed: the sources did not answer the question.",
    );
  });

  it("counts the proposals still waiting for a person", () => {
    expect(proposalSummary({ status: "answered", proposals: [proposal(0, "pending")] })).toBe(
      "1 finding proposed, 1 waiting for a person",
    );
    expect(
      proposalSummary({
        status: "answered",
        proposals: [proposal(0, "accepted"), proposal(1, "pending"), proposal(2, "pending")],
      }),
    ).toBe("3 findings proposed, 2 waiting for a person");
    expect(
      proposalSummary({ status: "answered", proposals: [proposal(0, "accepted"), proposal(1, "rejected")] }),
    ).toBe("2 findings proposed, all decided");
  });
});

describe("chosenSources", () => {
  it("returns the ticked sources once each", () => {
    const form = new FormData();
    form.append("source_ids", "a");
    form.append("source_ids", "b");
    form.append("source_ids", "a");
    form.append("question", "Why?");
    expect(chosenSources(form)).toEqual(["a", "b"]);
  });

  it("returns null when none is ticked, so the API picks the recent ones", () => {
    const form = new FormData();
    form.append("question", "Why?");
    expect(chosenSources(form)).toBeNull();
    form.append("source_ids", "");
    expect(chosenSources(form)).toBeNull();
  });
});

describe("questionStatus (bug sweep T1-30)", () => {
  it("says No answer, not a green Answered, when nothing was proposed", () => {
    expect(questionStatus({ status: "answered", proposals: [] })).toEqual({ label: "No answer", tone: "neutral" });
    expect(questionStatus({ status: "requested", proposals: [] }).label).toBe("Asked");
  });
});
