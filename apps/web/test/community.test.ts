import { describe, expect, it } from "vitest";

import {
  answersByComment,
  assistantDraft,
  assistantLine,
  assistantSummary,
  categoryText,
  commentStatus,
  escalationReason,
  repliesByComment,
  replyStatus,
  replyWindow,
  triageText,
} from "@/lib/community";

describe("community", () => {
  it("says who categorized a comment", () => {
    expect(categoryText({ status: "escalated", category: "escalate", categorized_by: "rule" })).toBe(
      "Escalate, by a rule",
    );
    expect(categoryText({ status: "handled", category: "spam", categorized_by: "person" })).toBe("Spam, by a person");
    expect(categoryText({ status: "new", category: null, categorized_by: null })).toBeNull();
  });

  it("names each status", () => {
    expect(commentStatus("escalated")).toEqual({ label: "Needs a person", tone: "danger" });
    expect(commentStatus("dismissed").label).toBe("Dismissed");
  });

  it("names reply states and groups replies by comment, oldest first", () => {
    expect(replyStatus("sent")).toEqual({ label: "Sent", tone: "success" });
    expect(replyStatus("failed").label).toBe("Not sent");
    const grouped = repliesByComment([
      { id: "r2", comment_id: "c1", created_at: "2026-12-14T10:00:00Z" },
      { id: "r1", comment_id: "c1", created_at: "2026-12-14T09:00:00Z" },
      { id: "r3", comment_id: "c2", created_at: "2026-12-14T08:00:00Z" },
    ]);
    expect(grouped.get("c1")?.map((r) => r.id)).toEqual(["r1", "r2"]);
    expect(grouped.get("c2")?.map((r) => r.id)).toEqual(["r3"]);
  });

  it("says what the community manager did", () => {
    expect(triageText({ status: "analysing", comment_ids: ["a", "b"], results: [] })).toEqual({
      text: "Reading 2 new comments.",
      tone: "info",
    });
    expect(triageText({ status: "failed", comment_ids: ["a"], results: [], reason: "It needs a passing evaluation." })).toEqual({
      text: "Could not sort the comments: It needs a passing evaluation.",
      tone: "danger",
    });
    const results = [
      { applied: true, category: "question", reply: true },
      { applied: true, category: "escalate", reply: false },
      { applied: false, category: "praise", reply: false },
    ];
    expect(triageText({ status: "answered", comment_ids: ["a", "b", "c"], results }).text).toBe(
      "Sorted 2 comments, sent 1 to a person, suggested 1 reply. 1 comment was sorted by people first.",
    );
  });

  it("says whether a WhatsApp reply can go now", () => {
    const now = Date.parse("2026-12-15T10:00:00Z");
    expect(replyWindow({ channel: "instagram" }, now)).toBeNull();
    expect(replyWindow({ channel: "whatsapp", contact_id: null }, now)).toEqual({ kind: "no_number" });
    const open = { channel: "whatsapp", contact_id: "c1", window_closes_at: "2026-12-16T09:00:00Z" };
    expect(replyWindow(open, now)).toEqual({ kind: "open", closes: "2026-12-16T09:00:00Z" });
    const closed = { ...open, window_closes_at: "2026-12-15T09:59:59Z" };
    expect(replyWindow(closed, now)).toEqual({ kind: "closed", closes: "2026-12-15T09:59:59Z" });
    expect(replyWindow({ ...open, window_closes_at: null }, now)).toEqual({ kind: "closed", closes: null });
  });

  it("says what the sales assistant does at each level", () => {
    const base = { enabled: true, ready: true, products: 3, level: 1, waiting: 0 };
    expect(assistantSummary({ ...base, enabled: false }).text).toMatch(/^Off\./);
    expect(assistantSummary(base)).toEqual({
      text: "On, drafting only. It writes an answer for each new message and you send it.",
      tone: "warning",
    });
    expect(assistantSummary({ ...base, level: 3 }).text).toMatch(/asks you to approve it/);
    const alone = assistantSummary({ ...base, level: 4, waiting: 2 });
    expect(alone.tone).toBe("success");
    expect(alone.text).toMatch(/on its own, day and night.*It is reading 2 messages now\.$/);
  });

  it("says what the sales assistant did with a message and which words a person may start from", () => {
    const answer = { comment_id: "c1", answer: "Shimla is INR 8,999." };
    expect(assistantLine({ ...answer, status: "answering" })?.text).toBe("The sales assistant is reading this message.");
    expect(assistantLine({ ...answer, status: "replied" })?.tone).toBe("success");
    expect(assistantLine({ comment_id: "c1", status: "handed_off", reason: "The customer wants to book." })?.text).toBe(
      "The sales assistant handed this to you: The customer wants to book.",
    );
    expect(assistantLine({ comment_id: "c1", status: "skipped", reason: "A person dealt with it." })).toBeNull();
    expect(assistantDraft({ ...answer, status: "drafted" })?.text).toBe("Shimla is INR 8,999.");
    expect(assistantDraft({ ...answer, status: "handed_off", handoff_code: "not_confident" })?.hint).toMatch(/not sure/);
    // A sent answer, a hand-off for another reason and an answer that failed the checks are no draft.
    expect(assistantDraft({ ...answer, status: "replied" })).toBeNull();
    expect(assistantDraft({ ...answer, status: "handed_off", handoff_code: "intent" })).toBeNull();
    expect(assistantDraft({ comment_id: "c1", status: "handed_off", handoff_code: "invalid_answer" })).toBeNull();
    expect(assistantDraft(undefined)).toBeNull();
    const newest = answersByComment([
      { comment_id: "c1", status: "replied", id: "new" },
      { comment_id: "c1", status: "failed", id: "old" },
    ]);
    expect(newest.get("c1")?.id).toBe("new");
  });
});

describe("why a comment went to a person", () => {
  it("is said without the rule's own name", () => {
    expect(escalationReason("escalation_terms@1: refund or compensation (refund)")).toBe(
      "it is about refund or compensation (it says “refund”)",
    );
    expect(escalationReason("escalation_terms@1: press or regulator")).toBe("press or regulator");
    expect(escalationReason("A teammate asked for a second look")).toBe("A teammate asked for a second look");
  });
});
