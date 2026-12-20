import { describe, expect, it } from "vitest";

import {
  canReplyNow,
  channelName,
  inboxHref,
  kindFilter,
  ownPage,
  progressLabel,
  replyLimit,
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
  });

  it("says why in words, without the rule's code name", () => {
    expect(whyText("escalation_terms@1: refund or compensation (refund)")).toBe("refund or compensation (refund)");
    expect(whyText("A teammate asked")).toBe("A teammate asked");
  });

  it("says how much waits", () => {
    expect(summary({ all: 0 })).toBe("Nothing is waiting.");
    expect(summary({ all: 4, needs_person: 0 })).toBe("4 waiting.");
    expect(summary({ all: 4, needs_person: 1 })).toBe("4 waiting, 1 needs a person.");
    expect(summary({ all: 4, needs_person: 2 })).toBe("4 waiting, 2 need a person.");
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
});
