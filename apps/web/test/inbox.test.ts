import { describe, expect, it } from "vitest";

import {
  bodyAfterTitle,
  canReplyNow,
  channelName,
  inboxHref,
  isNotSent,
  kindCount,
  kindFilter,
  lastNotSent,
  notSentText,
  needsPersonCount,
  personReason,
  ownPage,
  progressLabel,
  replyLimit,
  shownLine,
  splitLong,
  summary,
  urgencyLabel,
  whyText,
} from "@/lib/inbox";

describe("one inbox", () => {
  it("names urgency, progress and channels in words", () => {
    expect(urgencyLabel("needs_person")).toEqual({ label: "Needs a person", tone: "danger" });
    expect(urgencyLabel("other").label).toBe("New");
    expect(progressLabel("none")).toBeNull();
    expect(progressLabel("replying")?.label).toBe("Reply on its way");
    // A reply held for a yes is not "on its way", and says so as every other page does.
    expect(progressLabel("approval")?.label).toBe("Waiting for approval");
    expect(progressLabel("answered")?.label).toBe("Answered before");
    expect(channelName("google_play")).toBe("Google Play");
    expect(channelName("stackexchange")).toBe("Stack Exchange");
    expect(channelName("new_thing")).toBe("New thing");
  });

  it("keeps one filter when the other changes", () => {
    expect(inboxHref("/o/a/b/c", "", false)).toBe("/o/a/b/c/inbox");
    expect(inboxHref("/o/a/b/c", "review", true)).toBe("/o/a/b/c/inbox?kind=review&urgency=needs_person");
    expect(kindFilter("email")).toBe("");
    expect(kindFilter("thread")).toBe("thread");
  });

  it("sends each kind to its own page", () => {
    expect(ownPage("/b", "review").href).toBe("/b/reviews");
    expect(ownPage("/b", "thread").href).toBe("/b/conversations");
    expect(ownPage("/b", "message").href).toBe("/b/community");
    // Opened at the item, in the list it is in.
    expect(ownPage("/b", "review", "r1").href).toBe("/b/reviews#review-r1");
    expect(ownPage("/b", "message", "c1", "escalated").href).toBe("/b/community?status=escalated#comment-c1");
  });

  it("says why in words, without the rule's code name", () => {
    expect(whyText("escalation_terms@1: refund or compensation (refund)")).toBe("it is about refund or compensation (it says “refund”)");
    // The sales assistant's hand-off names neither the agent nor the check's code.
    const handed = whyText("d9.sales_assistant@1: Its answer failed the checks (no_answer).");
    expect(handed).not.toMatch(/d9|sales_assistant@|no_answer/);
    expect(whyText("d9.sales_assistant@1: The assistant was not sure (medium).")).toBe("The assistant was not sure.");
    expect(whyText("A teammate asked")).toBe("A teammate asked");
  });

  it("says how much waits", () => {
    expect(summary({ all: 0 })).toBe("Nothing is waiting.");
    expect(summary({ all: 4, needs_person: 0 })).toBe("4 waiting.");
    expect(summary({ all: 4, needs_person: 1 })).toBe("4 waiting, 1 needs a person.");
    expect(summary({ all: 4, needs_person: 2 })).toBe("4 waiting, 2 need a person.");
    expect(summary({ all: 4, needs_person: 2 }, true)).toBe("In all, 4 waiting, 2 need a person.");
    expect(summary({ all: 153823, needs_person: 30643 })).toBe("1,53,823 waiting, 30,643 need a person.");
    // W2-5: messages nobody may answer are counted apart.
    expect(summary({ all: 4, needs_person: 2, blocked: 3 })).toBe(
      "4 waiting, 2 need a person. 3 messages cannot be answered: the customer stopped messages or is on the do-not-contact list.",
    );
    expect(summary({ all: 0, blocked: 1 })).toBe(
      "Nothing is waiting. 1 message cannot be answered: the customer stopped messages or is on the do-not-contact list.",
    );
  });

  it("counts each chip within the other filter", () => {
    const counts = { all: 28, needs_person: 4, review: 7, comment: 20, "review:needs_person": 0, "comment:needs_person": 4 };
    expect(kindCount(counts, "review", false)).toBe(7);
    expect(kindCount(counts, "", false)).toBe(28);
    expect(kindCount(counts, "review", true)).toBe(0);
    expect(kindCount(counts, "comment", true)).toBe(4);
    expect(kindCount(counts, "", true)).toBe(4);
    expect(needsPersonCount(counts, "")).toBe(4);
    expect(needsPersonCount(counts, "review")).toBe(0);
    expect(needsPersonCount(counts, "thread")).toBe(0);
  });

  it("says when the list holds only the most urgent of those waiting", () => {
    const counts = { all: 153823, needs_person: 30643, comment: 153522, "comment:needs_person": 30620 };
    expect(shownLine(counts, "", false, 50)).toBe("Showing the 50 most urgent of 1,53,823.");
    expect(shownLine(counts, "comment", true, 50)).toBe("Showing the 50 most urgent of 30,620.");
    expect(shownLine({ all: 12 }, "", false, 12)).toBe("");
    expect(shownLine({ all: 0 }, "", false, 0)).toBe("");
  });

  it("says when the last reply was not sent", () => {
    expect(progressLabel("failed")).toEqual({ label: "Last reply not sent", tone: "danger" });
    expect(isNotSent("failed")).toBe(true);
    expect(isNotSent("replying")).toBe(false);
  });

  it("shows a long message's first lines and keeps the rest", () => {
    expect(splitLong("Short one.")).toEqual({ head: "Short one.", rest: "" });
    const words = Array.from({ length: 200 }, (_, n) => `word${n}`).join(" ");
    const long = splitLong(words);
    expect(long.head.length).toBeLessThanOrEqual(600);
    expect(`${long.head} ${long.rest}`).toBe(words);
    const lines = splitLong("1\n2\n3\n4\n5\n6\n7\n8");
    expect(lines.head).toBe("1\n2\n3\n4\n5\n6");
    expect(lines.rest).toBe("7\n8");
    const url = `https://example.com/${"x".repeat(900)}`;
    expect(splitLong(url).head + splitLong(url).rest).toBe(url);
  });

  it("offers a reply only where one can go from here", () => {
    const now = Date.parse("2026-12-20T10:00:00Z");
    expect(canReplyNow({ kind: "comment" }, now)).toBe(true);
    expect(canReplyNow({ kind: "thread" }, now)).toBe(false);
    const open = { kind: "message", contact_id: "c", window_closes_at: "2026-12-20T12:00:00Z" };
    expect(canReplyNow(open, now)).toBe(true);
    expect(canReplyNow({ ...open, window_closes_at: "2026-12-20T09:00:00Z" }, now)).toBe(false);
    expect(canReplyNow({ ...open, contact_id: null }, now)).toBe(false);
    expect(replyLimit("review", "google_play")).toBe(350);
    expect(replyLimit("message", "whatsapp")).toBe(4096);
    expect(replyLimit("comment", "instagram")).toBeUndefined();
  });

  it("prints a thread's body only when it adds to the title", () => {
    const t = "flights came up again at work today. Half the team has a story about it.";
    expect(bodyAfterTitle(t, t)).toBe("");
    expect(bodyAfterTitle(t, `  ${t}\n`)).toBe("");
    expect(bodyAfterTitle("Refund help", "Refund help. I waited 3 weeks.")).toBe("Refund help. I waited 3 weeks.");
    expect(bodyAfterTitle(null, "hello")).toBe("hello");
  });

  it("says why a person only while the item needs one", () => {
    expect(personReason("needs_person", "escalation_terms@1: refund or compensation (refund)")).toBe(
      "it is about refund or compensation (it says “refund”)",
    );
    expect(personReason("other", "escalation_terms@1: refund or compensation (refund)")).toBeNull();
    expect(personReason("needs_person", null)).toBeNull();
  });

  it("gives back a refused reply's words and reason", () => {
    expect(
      lastNotSent([
        { status: "failed", text: "Sorry, we will call you", reason: "The platform refused it: simulated rejection" },
        { status: "sent", text: "older", reason: null },
      ]),
    ).toEqual({ text: "Sorry, we will call you", reason: "The platform refused it: simulated rejection", requestedBy: null });
    expect(lastNotSent([{ status: "sent", text: "x", reason: null }])).toBeNull();
    expect(lastNotSent([{ status: "failed", text: "x", reason: " " }])).toEqual({ text: "x", reason: null, requestedBy: null });
    expect(lastNotSent([])).toBeNull();
  });

  it("says whose reply was not sent, and does not repeat a reason already shown (W2-8, W2-10)", () => {
    const writer = { reason: "Withdrawn by the person who asked, so it was not sent.", requestedBy: "u-writer" };
    expect(notSentText(writer, "u-owner", false)).toBe(
      "The last reply was not sent. Withdrawn by the person who asked, so it was not sent. It is back in the box: change it or send it again.",
    );
    expect(notSentText(writer, "u-writer", false)).toMatch(/^Your last reply was not sent\. /);
    expect(notSentText({ reason: "This number is on the do-not-contact list", requestedBy: "u-owner" }, "u-owner", true)).toBe(
      "Your last reply was not sent, for the reason above.",
    );
    expect(notSentText(null, "u-owner", false)).toBe("The last reply was not sent: see why on its own page, or write it again.");
  });
});
