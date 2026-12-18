import { describe, expect, it } from "vitest";

import { notesOf, outdated, waitingProposals, warningLine } from "@/lib/ad-proposals";
import type { AdDecision } from "@/lib/ads";

const decision = (over: Partial<AdDecision>): AdDecision =>
  ({
    id: "d",
    ad_campaign_id: "c",
    kind: "pause",
    change: {},
    rationale: "Clicks got dearer.",
    data_refs: ["kpi:cpc"],
    expected_outcome: { kpi_key: "cpc", direction: "decrease", change_percent: 10, within_days: 7 },
    observed_outcome: null,
    status: "proposed",
    action_request_id: null,
    proposed_by_type: "agent",
    proposed_by_ref: "d8.media_buyer@1",
    evaluate_after: null,
    requested_by: null,
    requested_at: null,
    requests: 0,
    attempts: 0,
    reason: null,
    executed_at: null,
    review_id: "r",
    agent_notes: { confidence: "low", warnings: ["over_change_limit: 25% > 20%"], campaign_version: 3 },
    created_at: "2026-12-17T10:00:00Z",
    ...over,
  }) as AdDecision;

describe("ad proposals", () => {
  it("lists only the agent's proposals that still wait for a person", () => {
    const waiting = decision({ id: "a" });
    const mine = decision({ id: "b", proposed_by_type: "user", proposed_by_ref: "u" });
    const done = decision({ id: "c", status: "rejected" });
    const launch = decision({ id: "l", kind: "launch", proposed_by_type: "user" });
    expect(waitingProposals([waiting, mine, done, launch]).map((d) => d.id)).toEqual(["a"]);
  });

  it("reads the agent's notes, and says when the campaign changed since", () => {
    const d = decision({});
    expect(notesOf(d)).toEqual({ confidence: "low", warnings: ["over_change_limit: 25% > 20%"], campaignVersion: 3 });
    expect(notesOf(decision({ agent_notes: null }))).toEqual({ confidence: null, warnings: [], campaignVersion: null });
    expect(outdated(d, 3)).toBe(false);
    expect(outdated(d, 4)).toBe(true);
  });

  it("says warnings in plain words and keeps codes it does not know", () => {
    expect(warningLine("over_change_limit: 25% > 20%")).toBe(
      "Moves the budget more than the routine limit of 20% a day: look closely before approving. (25% > 20%)",
    );
    expect(warningLine("something_new: detail")).toBe("something_new: detail");
  });
});
