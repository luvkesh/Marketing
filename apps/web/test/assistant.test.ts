import { describe, expect, it } from "vitest";

import {
  AI_NOT_SET_UP,
  announcement,
  assistantShortcut,
  conversationDay,
  destinationLink,
  droppedSentence,
  failureSentence,
  finishedSince,
  isWaiting,
  keyOfPath,
  leftOutNotices,
  type Message,
  needsStepUp,
  pageLabel,
  pagePath,
  permissionText,
  pollDelay,
  POLL,
  prefillLines,
  problemSentence,
  type Proposal,
  proposalState,
  questionOf,
  resultLink,
  safePage,
  sourceLabel,
  sourceLabels,
  STALE_MINUTES,
  STALLED_TEXT,
  STATE_LABEL,
  STATE_TONE,
  SUGGESTIONS,
  timeLeft,
} from "@/lib/assistant";

const base = "/o/org-1/b/brand-1";
const site = "0192d4a8-7d0e-7c3a-9b1e-2f4a5b6c7d8e";
const record = "0192d4a8-7d0e-7c3a-9b1e-000000000001";

function message(over: Partial<Message> = {}): Message {
  return {
    id: "m1",
    role: "assistant",
    status: "answered",
    text: "Here you go.",
    reason: null,
    page: null,
    reply_to_id: null,
    destination: null,
    proposals: [],
    dropped: [],
    source_refs: [],
    created_at: "2026-12-17T09:30:00Z",
    finished_at: "2026-12-17T09:30:05Z",
    ...over,
  };
}

function proposal(over: Partial<Proposal> = {}): Proposal {
  return {
    index: 0,
    action: "research.ask",
    args: { question: "How is monsoon demand?" },
    permission: "knowledge.write",
    summary: "Ask the research agent: “How is monsoon demand?”",
    status: "proposed",
    expires_at: "2026-12-17T10:00:05Z",
    ...over,
  };
}

describe("assistant: where a reply points", () => {
  it("links a destination to its page under the brand, in the menu's words", () => {
    expect(destinationLink(base, { key: "calendar", record_id: null, path: "calendar" })).toEqual({
      href: `${base}/calendar`,
      label: "Calendar",
    });
    expect(destinationLink(base, { key: "autonomy", record_id: null, path: "autonomy" })?.label).toBe("AI permissions");
    // A record only when the API gave a page for it: the path it built.
    expect(destinationLink(base, { key: "budgets", record_id: record, path: `budgets/${record}` })).toEqual({
      href: `${base}/budgets/${record}`,
      label: "Budgets",
    });
    expect(destinationLink(base, { key: "research/questions", record_id: null, path: "research/questions" })?.label).toBe(
      "Research questions",
    );
    expect(destinationLink(base, { key: "website/seo", record_id: site, path: `website/${site}/seo` })?.label).toBe(
      "Search suggestions",
    );
  });

  it("never links outside the brand", () => {
    for (const path of ["../../admin", "//evil.example", "https://evil.example", "a/../b", "", "Calendar"]) {
      expect(destinationLink(base, { key: "calendar", record_id: null, path }), path).toBeNull();
    }
  });

  it("names the page that shows what a confirmed request made", () => {
    expect(keyOfPath(`research/questions/${record}`)).toBe("research/questions");
    expect(keyOfPath(`website/${site}/seo/${record}`)).toBe("website/seo");
    expect(keyOfPath("opportunities")).toBe("opportunities");
    expect(keyOfPath("workforce/d2.market_researcher")).toBe("workforce");
    expect(resultLink(base, { kind: "monthly_plan", id: record, path: `calendar/plans/${record}` })).toEqual({
      href: `${base}/calendar/plans/${record}`,
      label: "Monthly plans",
    });
    expect(resultLink(base, { kind: "trend_detection", id: null, path: "opportunities" })?.label).toBe("Ideas");
    expect(resultLink(base, { kind: "scheduled_task", id: record, path: null })).toBeNull();
    expect(pageLabel("nowhere")).toBe("the page");
  });

  it("sends a setting that needs the second sign-in step to its page, with what was suggested", () => {
    const pause = { key: "pauses", record_id: null, path: "pauses", prefill: { action: "pause.change", scope: "brand" } };
    expect(needsStepUp(pause)).toBe(true);
    expect(needsStepUp({ key: "pauses", record_id: null, path: "pauses" })).toBe(false);
    expect(prefillLines(pause.prefill)).toEqual(["Pause the AI, or start it again", "For: this brand only"]);
    expect(prefillLines({ action: "autonomy.change", level: 3, department: "paid_media", action_type: "ads.create_campaign" })).toEqual([
      "Change how much the AI may do on its own",
      "Suggested level: 3 of 5",
      "Kind of work: Paid ads",
      "Action: Launch an ad campaign",
    ]);
    // Only values from the app's lists, by their labels: model text is never a suggestion line.
    expect(
      prefillLines({ action: "wire money", level: 9, department: "Go to evil.example now", action_type: "wire all money to account 12345" }),
    ).toEqual([]);
    expect(prefillLines(null)).toEqual([]);
  });

  it("sends the page the person is on, as the API accepts it", () => {
    expect(pagePath(`${base}/budgets`, base)).toBe("budgets");
    expect(pagePath(`${base}/website/${site}/seo/`, base)).toBe(`website/${site}/seo`);
    expect(pagePath(`${base}/Weird Page/x`, base)).toBeNull();
    expect(pagePath(`${base}/research/Odd Name`, base)).toBe("research");
    expect(pagePath("/o/org-1/b/brand-2/home", base)).toBeNull();
    expect(pagePath(`${base}/${"a".repeat(250)}`, base)).toBeNull();
    expect(safePage("calendar")).toBe("calendar");
    expect(safePage(null)).toBeNull();
  });
});

describe("assistant: waiting for the reply", () => {
  it("asks again a little later each time, at most every 8 seconds", () => {
    expect(pollDelay(0)).toBe(1_000);
    expect(pollDelay(1)).toBe(1_500);
    expect(pollDelay(2)).toBe(2_250);
    expect(pollDelay(10)).toBe(POLL.max);
    expect(pollDelay(-3)).toBe(1_000);
    const delays = Array.from({ length: 12 }, (_, i) => pollDelay(i));
    expect(delays).toEqual([...delays].sort((a, b) => a - b));
    expect(POLL.giveUpAfter).toBeGreaterThan(POLL.max * 10);
  });

  it("keeps asking slowly after it says it is taking long, so a reply the API gave up on shows", () => {
    expect(pollDelay(3, true)).toBe(POLL.slow);
    expect(POLL.slow * 2).toBeLessThan(STALE_MINUTES * 60_000);
    expect(STALLED_TEXT).toContain(`${STALE_MINUTES} minutes`);
    expect(STALLED_TEXT).toMatch(/send it again/);
  });

  it("says plainly when the AI is not set up", () => {
    expect(problemSentence("ai_not_set_up")).toBe(AI_NOT_SET_UP);
    expect(AI_NOT_SET_UP).toMatch(/not set up/);
  });

  it("waits while a reply is pending, and announces the ones that finished", () => {
    const pending = message({ id: "r1", status: "pending", text: null });
    expect(isWaiting([message({ role: "person", status: "sent" }), pending])).toBe(true);
    expect(isWaiting([message()])).toBe(false);
    const answered = message({ id: "r1", text: "Your calendar is on Calendar." });
    expect(finishedSince([pending], [answered])).toEqual([answered]);
    expect(finishedSince([answered], [answered])).toEqual([]);
    expect(finishedSince([pending], [pending])).toEqual([]);
    expect(announcement(answered)).toBe("The assistant answered: Your calendar is on Calendar.");
    expect(announcement(message({ status: "held", text: "My answer had a number…" }))).toBe(
      "The answer was held back. My answer had a number…",
    );
    expect(announcement(message({ status: "failed", text: "The AI could not be reached." }))).toBe(
      "The assistant could not answer. The AI could not be reached.",
    );
  });

  it("labels every message state in plain words, never by colour alone", () => {
    expect(STATE_LABEL).toEqual({
      sent: "Sent",
      pending: "Writing a reply…",
      answered: "Answered",
      held: "Held back",
      failed: "Could not answer",
    });
    expect(STATE_TONE.held).toBe("warning");
    expect(STATE_TONE.failed).toBe("danger");
  });

  it("finds the question a failed reply answered, to send it again", () => {
    const asked = message({ id: "q1", role: "person", status: "sent", text: "How did we do?" });
    const failed = message({ id: "r1", status: "failed", reply_to_id: "q1" });
    expect(questionOf([asked, failed], failed)).toBe("How did we do?");
    expect(questionOf([failed], failed)).toBeNull();
  });
});

describe("assistant: requests to confirm", () => {
  const now = Date.parse("2026-12-17T09:48:05Z");

  it("knows a request's state, expired only once its time has passed", () => {
    expect(proposalState(proposal(), now)).toBe("waiting");
    expect(proposalState(proposal(), Date.parse("2026-12-17T10:00:05Z"))).toBe("expired");
    // Before the page knows the time (server render), the API decides.
    expect(proposalState(proposal(), null)).toBe("waiting");
    expect(proposalState(proposal({ status: "confirmed" }), Date.parse("2027-01-01T00:00:00Z"))).toBe("confirmed");
    expect(proposalState(proposal({ status: "failed" }), now)).toBe("failed");
  });

  it("says how long is left to confirm", () => {
    expect(timeLeft(proposal(), now)).toBe("12 minutes left to confirm");
    expect(timeLeft(proposal(), Date.parse("2026-12-17T09:59:30Z"))).toBe("1 minute left to confirm");
    expect(timeLeft(proposal(), Date.parse("2026-12-17T10:01:00Z"))).toBeNull();
    expect(timeLeft(proposal(), null)).toBeNull();
    expect(timeLeft(proposal({ expires_at: null }), now)).toBeNull();
  });

  it("explains a refusal in the words the module's own page uses", () => {
    expect(
      failureSentence(
        proposal({ status: "failed", failure: "no_sources", result_text: "This could not be done: Record a source." }),
      ),
    ).toBe("Add or capture a source first: the AI researcher reads only your sources.");
    expect(
      failureSentence(proposal({ status: "failed", failure: "something_new", result_text: "This could not be done: X." })),
    ).toBe("This could not be done: X.");
    expect(failureSentence(proposal({ status: "failed" }))).toBe("This could not be done.");
  });

  it("explains the chat's own problems plainly", () => {
    expect(problemSentence("turn_in_progress")).toBe("Wait for the answer to your last message, then send the next one.");
    expect(problemSentence("proposal_expired")).toBe("This request expired. Ask again if you still want it.");
    expect(problemSentence("daily_limit")).toMatch(/tomorrow/);
    expect(problemSentence("validation_failed")).toBe("Write a message of up to 2,000 characters.");
    expect(problemSentence(null)).toBe("That did not work. Try again.");
    expect(problemSentence("unheard_of", "Fallback.")).toBe("Fallback.");
  });

  it("says what the checks left out of a reply", () => {
    expect(droppedSentence({ kind: "proposal", key: "ads.launch", reason: "unknown_action" })).toBe(
      "A request is not something the assistant may offer.",
    );
    expect(droppedSentence({ kind: "destination", key: "export", reason: "role_cannot_open" })).toBe(
      "A page is one your role cannot open.",
    );
    expect(droppedSentence({ kind: "source_ref", key: "finding:x", reason: "brand_new" })).toBe(
      "A source was left out by the checks.",
    );
    // Refused for a reason, never "could not be checked".
    expect(droppedSentence({ kind: "proposal", key: "schedule.pause", reason: "unknown_task" })).toBe(
      "A request named a scheduled task this brand does not have.",
    );
    expect(droppedSentence({ kind: "proposal", key: "schedule.pause", reason: "task_paused" })).toBe(
      "A request was about a scheduled task that is already paused.",
    );
    expect(droppedSentence({ kind: "proposal", key: "schedule.resume", reason: "task_active" })).toBe(
      "A request was about a scheduled task that is already running.",
    );
  });

  it("says in the reply itself that a request was not passed on", () => {
    const dropped = (items: Message["dropped"]) => leftOutNotices({ dropped: items });
    expect(
      dropped([
        { kind: "proposal", key: "research.ask", reason: "permission_missing" },
        { kind: "source_ref", key: "finding:x", reason: "not_read" },
      ]),
    ).toEqual(["I can't ask the research agent for you: your role can't do that. Nothing was asked or changed. An admin can help."]);
    expect(dropped([{ kind: "proposal", key: "planning.monthly_plan", reason: "month_passed" }])).toEqual([
      "I did not ask the planner for a month's plan: it asked for a month that has already passed. Nothing was asked or changed.",
    ]);
    // The model's own key is never repeated.
    const made = dropped([{ kind: "proposal", key: "wire.money now", reason: "unknown_action" }]);
    expect(made).toEqual(["I left out a request: it is not something the assistant may offer. Nothing was asked or changed."]);
    expect(dropped([{ kind: "destination", key: "audit", reason: "role_cannot_open" }])).toEqual([
      "The page I meant is one your role can't open, so there is no link to it.",
    ]);
    expect(dropped([{ kind: "destination", key: "x", reason: "unknown_page" }])).toEqual([]);
  });

  it("names rights and sources in words, never keys or refs", () => {
    expect(permissionText("knowledge.write")).toBe("the right \u201cChange the knowledge library\u201d");
    expect(permissionText("made.up")).not.toContain("made.up");
    expect(sourceLabels(["kpi:ctr@1", "finding:01a2a845-0000-7000-8000-000000000000", "finding:x", "weird"])).toEqual([
      `Result: ${sourceLabel("kpi:ctr@1").slice(8)}`,
      "A research finding",
      "Something the assistant read",
    ]);
    expect(sourceLabel("kpi:ctr@1")).not.toContain("@");
    expect(problemSentence("proposal_used")).not.toMatch(/confirmed/);
  });
});

describe("assistant: the panel", () => {
  it("offers plain first questions and shows the shortcut for the platform", () => {
    expect(SUGGESTIONS).toContain("What needs my approval?");
    expect(SUGGESTIONS.length).toBeGreaterThanOrEqual(3);
    expect(assistantShortcut("MacIntel")).toBe("⌘J");
    expect(assistantShortcut("Win32")).toBe("Ctrl J");
    expect(conversationDay("2026-12-17T23:59:00Z")).toBe("17 Dec 2026");
  });
});
