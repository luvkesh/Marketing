import { describe, expect, it } from "vitest";

import {
  assigneeLabel,
  executionLabel,
  heldMessage,
  layers,
  personStepOpen,
  RUN_EMPTY_TITLE,
  RUN_STATUSES,
  runLabel,
  runStatusFrom,
  type RunTask,
  spendLabel,
  startedBy,
  stateLabel,
  stateTone,
  taskCounts,
  taskLabel,
  waitsFor,
} from "@/lib/workflows";

function task(id: string, key: string, depth: number, dependsOn: string[] = [], extra: Partial<RunTask> = {}): RunTask {
  return {
    id,
    key,
    agent_key: "d10.data_analyst",
    state: "draft",
    state_reason: null,
    depth,
    revisions: 0,
    depends_on: dependsOn,
    executions: 0,
    cost_nanos: {},
    last_execution_status: null,
    last_execution_reason: null,
    updated_at: "2026-12-13T10:00:00Z",
    ...extra,
  };
}

describe("workflow run helpers", () => {
  it("names runs, states and tabs", () => {
    expect(runLabel("weekly_review", 1)).toBe("Weekly review (version 1)");
    expect(runLabel("content.weekly", 2)).toBe("Content weekly (version 2)");
    expect(stateLabel("awaiting_approval")).toBe("Waiting for approval");
    expect(stateLabel("qa_review")).toBe("Being checked");
    expect(stateLabel("qa_rework")).toBe("QA rework");
    expect(stateLabel("schedule")).toBe("A schedule");
    expect(assigneeLabel("d10.data_analyst@1")).toBe("Data analyst (AI, version 1)");
    expect(assigneeLabel("d5.brand_guardian")).toBe("Brand guardian (AI)");
    expect(assigneeLabel(null)).toBe("A person");
    expect(stateTone("paused")).toBe("warning");
    expect(stateTone("failed")).toBe("danger");
    expect(stateTone("draft")).toBe("neutral");
    expect(runStatusFrom("held")).toBe("held");
    expect(runStatusFrom(["ended", "x"])).toBe("ended");
    expect(runStatusFrom("odd")).toBe("all");
    expect(heldMessage("paused")).toMatch(/start nothing new/);
    expect(heldMessage("x")).toBeNull();
  });

  it("counts tasks in state machine order", () => {
    expect(taskCounts({})).toBe("No tasks yet");
    expect(taskCounts({ planned: 1, draft: 2 })).toBe("3 tasks: 2 draft, 1 planned");
    expect(taskCounts({ paused: 1, in_progress: 1, novel: 1 })).toBe("3 tasks: 1 in progress, 1 paused, 1 novel");
  });

  it("shows spend exactly, and says when there is none", () => {
    expect(spendLabel({})).toBe("No AI cost");
    expect(spendLabel({ USD: 2_000_003 })).toBe("$0.002");
    expect(spendLabel({ USD: 3 })).toBe("< $0.0001");
  });

  it("lays the graph out by depth and names what each task waits for", () => {
    const analyse = task("a", "analyse", 1);
    const plan = task("p", "plan", 2, ["a"]);
    const review = task("r", "review", 3, ["p", "a"], { agent_key: null });
    const brief = task("b", "brief", 2, ["a"]);
    const all = [review, plan, analyse, brief];
    expect(layers(all).map((column) => column.map((t) => t.key))).toEqual([["analyse"], ["brief", "plan"], ["review"]]);
    expect(waitsFor(review, all)).toEqual(["Analyse the results", "Plan"]);
    expect(waitsFor(analyse, all)).toEqual([]);
    expect(waitsFor(task("x", "x", 2, ["gone"]), all)).toEqual(["an unknown task"]);
  });

  it("names tasks in words, not by their keys", () => {
    expect(taskLabel("brand-review")).toBe("Brand review");
    expect(taskLabel("analyse-performance")).toBe("Analyse the week's results");
    expect(taskLabel("check_links-now")).toBe("Check links now");
    expect(taskLabel("sign-off")).toBe("Sign-off by a person");
  });

  it("points a person's open step to where people act", () => {
    expect(personStepOpen(task("s", "sign-off", 3, [], { agent_key: null, state: "planned" }))).toBe(true);
    expect(personStepOpen(task("s", "sign-off", 3, [], { agent_key: null, state: "completed" }))).toBe(false);
    expect(personStepOpen(task("a", "analyse", 1))).toBe(false);
  });

  it("describes agent runs, and nothing for a person's task", () => {
    expect(executionLabel(task("a", "analyse", 1))).toBe("Not run yet");
    expect(executionLabel(task("r", "review", 1, [], { agent_key: null }))).toBeNull();
    expect(
      executionLabel(
        task("a", "analyse", 1, [], {
          executions: 2,
          last_execution_status: "escalated",
          last_execution_reason: "validation_failed",
        }),
      ),
    ).toBe("2 runs, last handed over (validation failed)");
    expect(executionLabel(task("a", "analyse", 1, [], { executions: 1, last_execution_status: "succeeded" }))).toBe(
      "1 run, last succeeded",
    );
  });
});

describe("startedBy", () => {
  it("names a person only when a person's account started the run", () => {
    expect(startedBy({ trigger_type: "manual", created_by: "user:01a29dfc-75cb-74b8-bfad-547e30d20c2d" })).toBe("A person");
    expect(startedBy({ trigger_type: "manual", created_by: "system:None" })).toBe("The system");
    expect(startedBy({ trigger_type: "api", created_by: "system:None" })).toBe("The system");
    expect(startedBy({ trigger_type: "manual", created_by: "agent:planner" })).toBe("An AI teammate");
    expect(startedBy({ trigger_type: "schedule", created_by: "system:None" })).toBe("A schedule");
    expect(startedBy({ trigger_type: "event", created_by: "user:x" })).toBe("Something that happened");
  });
});

describe("empty run lists", () => {
  it("say plainly that nothing is there under each filter", () => {
    expect(RUN_STATUSES.map((s) => RUN_EMPTY_TITLE[s])).toEqual([
      "Nothing running yet",
      "Nothing running right now",
      "Nothing paused or blocked",
      "Nothing finished yet",
    ]);
  });
});
