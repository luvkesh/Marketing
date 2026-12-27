import { describe, expect, it } from "vitest";

import {
  CHANGE_OPEN,
  changeBadge,
  changeText,
  attemptsText,
  byUrgency,
  destinations,
  freeDestinations,
  inZone,
  localInput,
  retryAt,
  needingAttention,
  attentionHeadline,
  postCopy,
  postHeadline,
  calendarInput,
  postLinkHint,
  postLinkText,
  postMarks,
  postMedia,
  publicationStatus,
  supersededIds,
  withOffset,
  gapMoved,
  gapNote,
} from "@/lib/publishing";

describe("publishing helpers", () => {
  it("names a post by its own copy (t4-10)", () => {
    expect(postHeadline({ copy: { text: "The hills are calling. #monsoon" } })).toBe("The hills are calling. #monsoon");
    expect(postHeadline({ copy: { text: "Body first", headline: "Hill towns are cool" } })).toBe("Hill towns are cool");
    expect(postHeadline({ copy: { text: "\n  First line\nSecond line" } })).toBe("First line");
    expect(postHeadline({ copy: { tweets: ["", "A thread starts here"] } })).toBe("A thread starts here");
    const long = postHeadline({ copy: { text: "Escape to the hills this monsoon with our handpicked stays in Coorg and Munnar" } });
    expect(long).toBe("Escape to the hills this monsoon with our handpicked stays…");
    expect(postHeadline({ copy: {} })).toBeNull();
    expect(postHeadline({})).toBeNull();
  });

  it("fills the When field with the calendar's time while it is ahead (t5-12)", () => {
    const now = new Date("2026-12-22T07:00:00Z");
    expect(calendarInput("2026-12-25T04:30:00Z", "Asia/Kolkata", now)).toBe("2026-12-25T10:00");
    expect(calendarInput("2026-12-20T04:30:00Z", "Asia/Kolkata", now)).toBeUndefined();
    expect(calendarInput(null, "Asia/Kolkata", now)).toBeUndefined();
  });

  it("says a hand-posted link is not verified and what link each channel takes (t4-11, t4-12)", () => {
    expect(postLinkText("posted_by_person")).toBe("Open the post (not verified)");
    expect(postLinkText("published")).toBe("Open the post");
    expect(postLinkHint("discord")).toContain("https://discord.com/channels/");
    expect(postLinkHint("email")).toContain("no post link");
    expect(postLinkHint("viber")).toContain("any https address");
  });

  it("adds the zone's offset to a wall-clock time", () => {
    expect(withOffset("2027-01-05T10:00", "Asia/Kolkata")).toBe("2027-01-05T10:00:00+05:30");
    expect(withOffset("2027-07-01T09:30", "Europe/London")).toBe("2027-07-01T09:30:00+01:00");
    expect(withOffset("2027-01-01T09:30", "America/New_York")).toBe("2027-01-01T09:30:00-05:00");
    expect(withOffset("tomorrow", "Asia/Kolkata")).toBeNull();
  });

  it("treats clock changes like the Calendar does (t1-07)", () => {
    // New York skips 02:00-03:00 on 14 Mar 2027: 02:30 moves forward to 03:30 EDT (07:30Z),
    // as planning/calendar.py to_instant stores it.
    expect(withOffset("2027-03-14T02:30", "America/New_York")).toBe("2027-03-14T03:30:00-04:00");
    expect(gapMoved("2027-03-14T02:30", "America/New_York")).toBe(true);
    expect(gapMoved("2027-03-14T03:30", "America/New_York")).toBe(false);
    expect(gapNote("2027-03-14T02:30", "America/New_York")).toBe(
      " 02:30 does not exist that day (the clocks go forward), so 03:30 is used.",
    );
    expect(gapNote("2027-03-14T03:30", "America/New_York")).toBe("");
    // 01:30 happens twice on 7 Nov 2027: the first one (EDT).
    expect(withOffset("2027-11-07T01:30", "America/New_York")).toBe("2027-11-07T01:30:00-04:00");
    // London skips 01:00-02:00 on 28 Mar 2027.
    expect(withOffset("2027-03-28T01:15", "Europe/London")).toBe("2027-03-28T02:15:00+01:00");
    // A zone east of UTC: Sydney skips 02:00-03:00 on 3 Oct 2027.
    expect(withOffset("2027-10-03T02:30", "Australia/Sydney")).toBe("2027-10-03T03:30:00+11:00");
    expect(withOffset("2027-04-04T02:30", "Australia/Sydney")).toBe("2027-04-04T02:30:00+11:00");
  });

  it("shows instants in the brand's zone", () => {
    expect(inZone("2027-01-05T04:30:00Z", "Asia/Kolkata")).toBe("5 Jan 2027, 10:00 IST");
    expect(localInput("2027-01-05T04:30:00Z", "Asia/Kolkata")).toBe("2027-01-05T10:00");
  });

  it("labels statuses and destinations", () => {
    expect(publicationStatus("awaiting_person").label).toBe("To post by hand");
    expect(publicationStatus("unknown").label).toBe("Outcome unknown");
    expect(publicationStatus("something_new").label).toBe("Something new");
    const accounts = [
      {
        account_id: "a1",
        display_name: "Aertrip IG",
        channel: "instagram",
        data_realm: "demo",
        formats: [{ format: "post", mode: "api" as const, reason: "" }],
      },
      {
        account_id: "a2",
        display_name: "Aertrip X",
        channel: "x",
        data_realm: "live",
        formats: [{ format: "post", mode: "api" as const, reason: "" }],
      },
    ];
    expect(destinations(accounts, "instagram", "post").map((d) => d.label)).toEqual([
      "Automatically: Aertrip IG (demo)",
      "A person posts it: no account",
    ]);
    expect(destinations(accounts, "instagram", "post").map((d) => d.name)).toEqual(["Aertrip IG (demo)", "No account"]);

    // An expired account a person would post on comes after the working ones (r2-N4).
    const mixed = [
      { account_id: "e", display_name: "LI expired", channel: "linkedin", data_realm: "live", formats: [{ format: "post", mode: "assisted" as const, reason: "The account is expired." }] },
      { account_id: "h", display_name: "LI by hand", channel: "linkedin", data_realm: "live", formats: [{ format: "post", mode: "assisted" as const, reason: "" }] },
      { account_id: "w", display_name: "LI works", channel: "linkedin", data_realm: "live", formats: [{ format: "post", mode: "api" as const, reason: "" }] },
    ];
    expect(destinations(mixed, "linkedin", "post").map((d) => d.value)).toEqual(["w", "h", "e", ""]);
  });

  it("offers only the places it is not already going out to (r2 N10)", () => {
    const choices = [
      { value: "a1", name: "IG", label: "Automatically: IG", mode: "api" as const, reason: "" },
      { value: "", name: "No account", label: "A person posts it: no account", mode: "assisted" as const, reason: "" },
    ];
    expect(freeDestinations(choices, [{ integration_account_id: null, status: "awaiting_person" }]).map((c) => c.value)).toEqual(["a1"]);
    expect(freeDestinations(choices, [{ integration_account_id: "a1", status: "cancelled" }])).toHaveLength(2);
    expect(
      freeDestinations(choices, [
        { integration_account_id: "a1", status: "scheduled" },
        { integration_account_id: null, status: "posted_by_person" },
      ]),
    ).toEqual([]);
  });
});

describe("byUrgency", () => {
  it("puts what needs a person first, then upcoming soonest first, then finished newest first", () => {
    const rows = [
      { id: "old-done", status: "published", scheduled_at: "2027-01-01T10:00:00Z" },
      { id: "late", status: "scheduled", scheduled_at: "2027-01-09T10:00:00Z" },
      { id: "held", status: "held", scheduled_at: "2027-01-08T10:00:00Z" },
      { id: "new-done", status: "posted_by_person", scheduled_at: "2027-01-03T10:00:00Z" },
      { id: "soon", status: "scheduled", scheduled_at: "2027-01-05T10:00:00Z" },
    ];
    expect(byUrgency(rows).map((r) => r.id)).toEqual(["held", "soon", "late", "new-done", "old-done"]);
  });

  it("marks each calendar entry with its most urgent post", () => {
    const marks = postMarks([
      { id: "1", calendar_entry_id: "a", status: "published" },
      { id: "2", calendar_entry_id: "a", status: "held" },
      { id: "3", calendar_entry_id: "b", status: "scheduled" },
      { id: "4", calendar_entry_id: "b", status: "posted_by_person" },
      { id: "5", calendar_entry_id: "c", status: "cancelled" },
      { id: "6", calendar_entry_id: "d", status: "awaiting_person" },
    ]);
    expect(marks.get("a")).toEqual({ label: "Post needs a person", tone: "danger" });
    expect(marks.get("b")).toEqual({ label: "Post scheduled", tone: "info" });
    expect(marks.has("c")).toBe(false);
    expect(marks.get("d")).toEqual({ label: "To post by hand", tone: "warning" });
  });

  it("counts only the entry's own channel, and an unknown outcome is checked, not a person's job", () => {
    const rows = [
      { id: "1", calendar_entry_id: "li", channel: "linkedin", status: "published" },
      { id: "2", calendar_entry_id: "li", channel: "x", status: "failed" },
      { id: "3", calendar_entry_id: "x", channel: "x", status: "unknown" },
      { id: "4", calendar_entry_id: "x", channel: "x", status: "published" },
    ];
    const channels = new Map([
      ["li", "linkedin"],
      ["x", "x"],
    ]);
    const marks = postMarks(rows, channels);
    expect(marks.get("li")).toEqual({ label: "Posted", tone: "success" });
    expect(marks.get("x")).toEqual({ label: "Checking if posted", tone: "info" });
    // Without the channels every post counts, as before.
    expect(postMarks(rows).get("li")).toEqual({ label: "Post needs a person", tone: "danger" });
  });

  it("says how many tries a publication had only when it matters", () => {
    expect(attemptsText({ attempts: 0, status: "scheduled" })).toBeNull();
    expect(attemptsText({ attempts: 1, status: "published" })).toBeNull();
    expect(attemptsText({ attempts: 1, status: "unknown" })).toBe("Tried once");
    expect(attemptsText({ attempts: 3, status: "published" })).toBe("Went out on try 3");
    expect(attemptsText({ attempts: 2, status: "unknown" })).toBe("Tried 2 of at most 5 times");
    expect(attemptsText({ attempts: 2, status: "failed" })).toBe("Tried 2 times");
  });

  it("stops counting a failure once it was scheduled again on the same account", () => {
    const failed = {
      id: "f",
      calendar_entry_id: "e",
      adaptation_id: "ad",
      integration_account_id: "acc",
      status: "failed",
      created_at: "2027-01-01T10:00:00Z",
      scheduled_at: "2027-01-01T10:00:00Z",
    };
    const again = { ...failed, id: "g", status: "published", created_at: "2027-01-01T11:00:00Z" };
    const elsewhere = { ...failed, id: "h", integration_account_id: "other", status: "scheduled", created_at: "2027-01-01T12:00:00Z" };
    expect([...supersededIds([failed, again])]).toEqual(["f"]);
    expect(needingAttention([failed, again])).toEqual([]);
    expect(postMarks([failed, again]).get("e")).toEqual({ label: "Posted", tone: "success" });
    // Another account, or a retry that was cancelled, leaves the failure standing.
    expect(needingAttention([failed, elsewhere]).map((r) => r.id)).toEqual(["f"]);
    expect(needingAttention([failed, { ...again, status: "cancelled" }]).map((r) => r.id)).toEqual(["f"]);
    expect(byUrgency([again, failed]).map((r) => r.id)).toEqual(["g", "f"]);
  });

  it("lays out an assisted post's copy and media as approved", () => {
    const content = {
      format: "thread",
      copy: { posts: ["One", "", "Two"], text: "  ", title: "Hills" },
      media: [{ asset_version_id: "v1", sha256: "x", mime: "image/jpeg" }, { sha256: "y" }],
    };
    expect(postCopy(content)).toEqual([
      { field: "posts", text: "One\nTwo" },
      { field: "title", text: "Hills" },
    ]);
    expect(postMedia(content)).toEqual([{ id: "v1", mime: "image/jpeg" }]);
    expect(postCopy({})).toEqual([]);
  });
});

describe("changeText", () => {
  const change = (kind: string, status: string, reason: string | null = null) => ({ kind, status, reason, attempts: 0 });
  it("says what a change to a published post does and where it is", () => {
    expect(changeText(change("delete", "queued"), null)).toEqual({
      text: "Delete the post: on its way, through your controls.",
      tone: "info",
    });
    expect(changeText(change("edit", "awaiting_approval"), 3).text).toBe("Update the post to v3: waiting for an approval.");
    expect(changeText(change("delete", "unknown", "The platform did not answer in time."), null)).toEqual({
      text: "Delete the post: The platform did not answer in time.",
      tone: "warning",
    });
    expect(changeText(change("delete", "unknown"), null).text).toBe("Delete the post: no answer yet. Trying again.");
    expect(changeText(change("edit", "done"), 3)).toEqual({ text: "Updated to v3 (checked).", tone: "success" });
    expect(changeText(change("delete", "done"), null).text).toBe("Deleted from the platform (checked).");
    expect(changeText(change("delete", "failed", "Your controls stopped it: paused"), null)).toEqual({
      text: "Delete the post failed: Your controls stopped it: paused",
      tone: "danger",
    });
    expect([...CHANGE_OPEN].sort()).toEqual(["awaiting_approval", "queued", "unknown"]);
  });
});

describe("Try again at", () => {
  it("starts a quarter of an hour ahead, on the next five minutes, in the brand's zone", () => {
    expect(retryAt(new Date("2027-01-05T04:31:10Z"), "Asia/Kolkata")).toBe("2027-01-05T10:20");
    expect(retryAt(new Date("2027-01-05T04:30:00Z"), "Asia/Kolkata")).toBe("2027-01-05T10:15");
  });
});

describe("changeBadge", () => {
  const change = (kind: string, status: string) => ({ kind, status, reason: null, attempts: 0 });
  it("names where a change is in a word, never its raw kind", () => {
    expect(changeBadge(change("delete", "done"))).toEqual({ label: "Taken down", tone: "neutral" });
    expect(changeBadge(change("delete", "queued"))).toEqual({ label: "On its way", tone: "info" });
    expect(changeBadge(change("edit", "done"))).toEqual({ label: "Updated", tone: "success" });
    expect(changeBadge(change("edit", "failed")).label).toBe("Failed");
  });
});

describe("attentionHeadline", () => {
  it("counts only what a person must act on, and says the rest apart (t4-8)", () => {
    const row = (id: string, status: string) => ({ id, status });
    expect(attentionHeadline([row("a", "held"), row("b", "failed"), row("c", "awaiting_person")])).toBe(
      "3 publications need a person.",
    );
    expect(attentionHeadline([row("a", "unknown"), row("b", "awaiting_approval")])).toBe(
      "1 waits for an approval. 1 is being checked: we are finding out whether it went out.",
    );
    expect(attentionHeadline([row("a", "failed"), row("b", "awaiting_approval"), row("c", "awaiting_approval")])).toBe(
      "1 publication needs a person. 2 wait for an approval.",
    );
    expect(attentionHeadline([row("a", "scheduled"), row("b", "published")])).toBeNull();
    expect(needingAttention([row("a", "unknown"), row("b", "awaiting_approval")])).toEqual([]);
  });
});
