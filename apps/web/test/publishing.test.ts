import { describe, expect, it } from "vitest";

import {
  CHANGE_OPEN,
  changeText,
  attemptsText,
  byUrgency,
  destinations,
  freeDestinations,
  inZone,
  localInput,
  postCopy,
  postMarks,
  postMedia,
  publicationStatus,
  withOffset,
} from "@/lib/publishing";

describe("publishing helpers", () => {
  it("adds the zone's offset to a wall-clock time", () => {
    expect(withOffset("2027-01-05T10:00", "Asia/Kolkata")).toBe("2027-01-05T10:00:00+05:30");
    expect(withOffset("2027-07-01T09:30", "Europe/London")).toBe("2027-07-01T09:30:00+01:00");
    expect(withOffset("2027-01-01T09:30", "America/New_York")).toBe("2027-01-01T09:30:00-05:00");
    expect(withOffset("tomorrow", "Asia/Kolkata")).toBeNull();
  });

  it("shows instants in the brand's zone", () => {
    expect(inZone("2027-01-05T04:30:00Z", "Asia/Kolkata")).toBe("5 Jan 2027, 10:00 IST");
    expect(localInput("2027-01-05T04:30:00Z", "Asia/Kolkata")).toBe("2027-01-05T10:00");
  });

  it("labels statuses and destinations", () => {
    expect(publicationStatus("awaiting_person").label).toBe("to post by hand");
    expect(publicationStatus("something_new").label).toBe("something new");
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
      "Aertrip IG (demo): publish automatically",
      "No account: a person posts it",
    ]);
  });

  it("offers only the places it is not already going out to (r2 N10)", () => {
    const choices = [
      { value: "a1", label: "IG", mode: "api" as const, reason: "" },
      { value: "", label: "No account: a person posts it", mode: "assisted" as const, reason: "" },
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
      { calendar_entry_id: "a", status: "published" },
      { calendar_entry_id: "a", status: "held" },
      { calendar_entry_id: "b", status: "scheduled" },
      { calendar_entry_id: "b", status: "posted_by_person" },
      { calendar_entry_id: "c", status: "cancelled" },
      { calendar_entry_id: "d", status: "awaiting_person" },
    ]);
    expect(marks.get("a")).toEqual({ label: "Post needs a person", tone: "danger" });
    expect(marks.get("b")).toEqual({ label: "Post scheduled", tone: "info" });
    expect(marks.has("c")).toBe(false);
    expect(marks.get("d")).toEqual({ label: "To post by hand", tone: "warning" });
  });

  it("says how many tries a publication had only when it matters", () => {
    expect(attemptsText({ attempts: 0, status: "scheduled" })).toBeNull();
    expect(attemptsText({ attempts: 1, status: "published" })).toBeNull();
    expect(attemptsText({ attempts: 1, status: "unknown" })).toBe("Tried once");
    expect(attemptsText({ attempts: 3, status: "published" })).toBe("Tried 3 times (at most 5)");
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
    expect(changeText(change("delete", "unknown", "Outcome unknown: no answer."), null)).toEqual({
      text: "Delete the post: Outcome unknown: no answer. Trying again.",
      tone: "warning",
    });
    expect(changeText(change("edit", "done"), 3)).toEqual({ text: "Updated to v3 (checked).", tone: "success" });
    expect(changeText(change("delete", "done"), null).text).toBe("Deleted from the platform (checked).");
    expect(changeText(change("delete", "failed", "Your controls stopped it: paused"), null)).toEqual({
      text: "Delete the post failed: Your controls stopped it: paused",
      tone: "danger",
    });
    expect([...CHANGE_OPEN].sort()).toEqual(["awaiting_approval", "queued", "unknown"]);
  });
});
