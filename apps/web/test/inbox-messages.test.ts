import { describe, expect, it } from "vitest";

import { COMMENT_KINDS, commentKind, communityHref } from "@/lib/community";
import {
  KIND_FILTERS,
  canReplyNow,
  channelName,
  inboxHref,
  isMetaChat,
  logoKey,
  platformFilter,
} from "@/lib/inbox";

// First Hello part 4: Instagram and Messenger private messages in Inbox and Comments & messages.
describe("private messages in the inbox", () => {
  it("keeps every filter in its links, and old links still work", () => {
    expect(inboxHref("/b", "message", false, "instagram")).toBe("/b/inbox?kind=message&platform=instagram");
    expect(inboxHref("/b", "", true)).toBe("/b/inbox?urgency=needs_person");
    expect(platformFilter("facebook")).toBe("facebook");
    expect(platformFilter("tiktok")).toBe("");
    expect(KIND_FILTERS.find((f) => f.value === "message")?.label).toBe("Private messages");
    expect(communityHref("/b", { status: "new", kind: "messages", platform: "" })).toBe(
      "/b/community?status=new&kind=messages",
    );
    expect(communityHref("/b", {})).toBe("/b/community");
    expect(commentKind("messages")).toBe("messages");
    expect(commentKind("x")).toBe("");
    expect(COMMENT_KINDS.map((k) => k.label)).toEqual(["All", "Comments", "Private messages"]);
  });

  it("names Instagram and Messenger chats and does not offer a reply from here yet", () => {
    expect(isMetaChat("instagram_dm")).toBe(true);
    expect(isMetaChat("messenger")).toBe(true);
    expect(isMetaChat("whatsapp")).toBe(false);
    expect(channelName("instagram_dm")).toBe("Instagram");
    expect(channelName("messenger")).toBe("Messenger");
    expect(logoKey("instagram_dm")).toBe("instagram");
    const now = Date.parse("2026-12-29T10:00:00Z");
    const open = { kind: "message", channel: "instagram_dm", window_closes_at: "2026-12-29T12:00:00Z" };
    expect(canReplyNow(open, now)).toBe(false);
    expect(canReplyNow({ ...open, channel: "whatsapp", contact_id: "c" }, now)).toBe(true);
  });
});
