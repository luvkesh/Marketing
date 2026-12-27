import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import {
  activityLabel,
  type AgentDetail,
  type AgentVersion,
  agentName,
  departmentName,
  departmentTerm,
  durationLabel,
  escalationLabel,
  findingText,
  OBJECTIVE_LABEL,
  objectiveLabel,
  handovers,
  issues,
  lookupLabel,
  outputFields,
  paragraphs,
  reasonLabel,
  prohibitedLabel,
  requestedLabel,
  redactionLabel,
  requesterLabel,
  shownVersion,
  statusFrom,
  statusLabel,
  statusTone,
  tokensLabel,
} from "@/lib/workforce";

describe("a run in plain words (t5-05)", () => {
  it("says why a run ended, never its reason code", () => {
    expect(reasonLabel("invalid_output")).toBe("Its answer was not in a form the app can use");
    expect(reasonLabel("validation_failed")).toBe("Its draft did not pass the app's checks");
    expect(reasonLabel("something_new")).toBe("The AI could not finish it");
  });

  it("names each look-up by what it does, not its tool id", () => {
    expect(lookupLabel({ tool: "claims.read", label: "Read the brand's approved claims", outcome: "ok" })).toBe(
      "Read the brand's approved claims: answered",
    );
    expect(lookupLabel({ tool: "settings_read", label: null, outcome: "refused" })).toBe(
      "A look-up the app does not know: refused: not one of its look-ups",
    );
  });

  it("shows an answer's fields in words and leaves internal ids out", () => {
    expect(
      outputFields({
        objective_id: "00000000-0000-0000-0000-000000000000",
        summary: "Bookings rose",
        items: [{ title: "Diwali post", campaign_id: "x", day: 3 }],
        confident: true,
      }),
    ).toEqual([
      ["Summary", "Bookings rose"],
      ["Items", "Title: Diwali post · Day: 3"],
      ["Confident", "Yes"],
    ]);
    expect(outputFields("plain")).toEqual([["Answer", "plain"]]);
  });
});

describe("workforce", () => {
  it("names agents and departments", () => {
    expect(agentName("d10.data_analyst")).toBe("Data analyst");
    expect(agentName("d5.brand_guardian")).toBe("Brand guardian");
    expect(agentName("cmo.planner")).toBe("CMO planner");
    expect(agentName("odd")).toBe("odd");
    expect(departmentName("qa_governance")).toBe("Quality checks");
    expect(departmentTerm("qa_governance")).toBe("QA and brand governance");
    expect(departmentTerm("research")).toBe("Research and intelligence");
    expect(departmentName("new_department")).toBe("New department");
    expect(escalationLabel("human.analyst")).toBe("an analyst on your team");
    expect(escalationLabel("human.marketer")).toBe("a marketer on your team");
    expect(escalationLabel("human.someone_new")).toBe("a person on your team");
    expect(escalationLabel("d4.creative_director")).toBe("Creative director");
    expect(prohibitedLabel(["*"])).toBe("Every action");
    expect(prohibitedLabel(["ads.*", "budget.*"])).toBe("Every ads action, Every budget action");
    expect(prohibitedLabel(["content.publish"])).toBe("Publish content");
    expect(requestedLabel([])).toBe("Nothing");
    expect(requestedLabel(["calendar.revise_future"])).toBe("Change planned calendar entries");
    expect(requesterLabel("workflow", null)).toBe("Review steps");
    expect(requesterLabel("user", "u-1")).toBe("A person");
    expect(requesterLabel("agent", "d5.brand_guardian@2")).toBe("Brand guardian");
    expect(requesterLabel("schedule", "weekly")).toBe("Schedule: weekly");
    expect(
      handovers({ on_invalid_output: "human.analyst", on_low_confidence: null, on_policy_flag: "d5.brand_guardian" }),
    ).toEqual([
      ["Invalid answer", "an analyst on your team"],
      ["A rule flags it", "Brand guardian"],
    ]);
    expect(paragraphs("You are\n  the analyst.\n\n\nCite every\nnumber.\n")).toEqual(["You are the analyst.", "Cite every number."]);
  });

  it("says how executions ended", () => {
    expect(
      activityLabel({
        executions: 0,
        by_status: {},
        cost_nanos: {},
        last_run_at: null,
      }),
    ).toBe("No runs");
    expect(
      activityLabel({
        executions: 4,
        by_status: { escalated: 1, succeeded: 2, blocked: 1 },
        cost_nanos: {},
        last_run_at: null,
      }),
    ).toBe("4 runs: 2 succeeded, 1 handed over, 1 blocked");
    expect(
      activityLabel({
        executions: 1,
        by_status: { failed: 1 },
        cost_nanos: {},
        last_run_at: null,
      }),
    ).toBe("1 run: 1 failed");
    expect([
      statusLabel("escalated"),
      statusTone("escalated"),
      statusTone("odd"),
    ]).toEqual(["Handed over", "warning", "neutral"]);
    expect(statusFrom("blocked")).toBe("blocked");
    expect(statusFrom(["failed", "x"])).toBe("failed");
    expect(statusFrom("all")).toBeNull();
    expect(statusFrom(undefined)).toBeNull();
    expect([
      durationLabel(25),
      durationLabel(1_250),
      durationLabel(59_960),
      durationLabel(125_000),
    ]).toEqual(["25 ms", "1.3 s", "1 min 0 s", "2 min 5 s"]);
  });

  it("shows the current version first, else the newest", () => {
    const version = (n: number, status: AgentVersion["status"]) =>
      ({ version: n, status }) as AgentVersion;
    const detail = (current: number | null, versions: AgentVersion[]) =>
      ({ current_version: current, versions }) as AgentDetail;
    expect(
      shownVersion(detail(1, [version(2, "draft"), version(1, "active")]))
        ?.version,
    ).toBe(1);
    expect(
      shownVersion(detail(null, [version(2, "retired"), version(1, "retired")]))
        ?.version,
    ).toBe(2);
  });
});

describe("an agent run", () => {
  it("says what was removed from a transcript and what a call used", () => {
    expect(redactionLabel({})).toBe("Nothing needed removing");
    expect(redactionLabel({ email: 1 })).toBe("1 email address removed");
    expect(redactionLabel({ phone: 2, email: 1, upi: 0, aadhaar: 1 })).toBe(
      "1 Aadhaar number, 1 email address and 2 phone numbers removed",
    );
    expect(redactionLabel({ new_kind: 3 })).toBe("3 new kinds removed");
    expect(tokensLabel({ input_tokens: 12000, output_tokens: 100, cache_read_tokens: 0, cache_write_tokens: 0 })).toBe(
      "12,000 in, 100 out",
    );
    expect(tokensLabel({ input_tokens: 10, output_tokens: 1, cache_read_tokens: 9000, cache_write_tokens: 5 })).toBe(
      "10 in, 1 out, 9,000 from cache, 5 cached",
    );
  });

  it("reads checks whatever their shape", () => {
    expect(findingText({ code: "banned_term", term: "guaranteed", at: ["body", 2] })).toBe(
      'Code: banned_term · Term: guaranteed · At: ["body",2]',
    );
    expect(findingText("odd")).toBe('"odd"');
    expect(
      issues({ version: 1, issues: [{ code: "uncited_number", severity: "block", path: "summary", detail: "1240" }, null] }),
    ).toEqual([
      { code: "uncited_number", severity: "block", path: "summary", detail: "1240" },
      { code: "", severity: "", path: "", detail: "" },
    ]);
    expect(issues({ version: 1 })).toEqual([]);
  });
});

describe("what a helper is judged on", () => {
  it("names every objective in the agent definitions in plain words", () => {
    const root = join(__dirname, "../../api/src/mos/agents/definitions");
    const files = readdirSync(root).flatMap((d) =>
      statSync(join(root, d)).isDirectory() ? readdirSync(join(root, d)).map((f) => join(root, d, f)) : [],
    );
    const keys = new Set<string>();
    for (const f of files.filter((f) => f.endsWith(".yaml"))) {
      const text = readFileSync(f, "utf8");
      const inline = /performance_objectives:\s*\[([^\]]*)\]/.exec(text)?.[1];
      const block = /performance_objectives:\s*\n((?:\s+- .*\n)+)/.exec(text)?.[1];
      for (const k of (inline ?? block ?? "").split(/[,\n]/)) {
        const key = k.replace(/^\s*-?\s*/, "").trim();
        if (key) keys.add(key);
      }
    }
    expect(keys.size).toBeGreaterThan(10);
    expect([...keys].filter((k) => !(k in OBJECTIVE_LABEL))).toEqual([]);
    expect(objectiveLabel("qa_first_pass_rate")).toBe("passes quality checks first time");
    expect(objectiveLabel("approved_without_changes_rate")).toBe("approved without changes");
  });
});
