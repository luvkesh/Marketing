import { describe, expect, it } from "vitest";

import { contentTitle, overviewEmpty, partialCoverage, postTitle, postsByExternalId } from "../lib/results";

describe("partialCoverage", () => {
  it("says when the readings cover only part of the period", () => {
    expect(partialCoverage(90, 60)).toBe("Data for 60 of 90 days only: the other days have no readings.");
  });
  it("says nothing for a full period or none at all", () => {
    expect(partialCoverage(30, 30)).toBeNull();
    expect(partialCoverage(30, 0)).toBeNull();
  });
});

describe("postTitle and contentTitle", () => {
  it("takes the first words and shortens long ones", () => {
    expect(postTitle({ text: "Five hill   stations\nwithin two hours" })).toBe("Five hill stations within two hours");
    expect(postTitle({ text: "x".repeat(80) }, 10)).toBe(`${"x".repeat(9)}…`);
    expect(postTitle({ title: "Monsoon getaways", text: "Body" })).toBe("Monsoon getaways");
    expect(postTitle({ posts: ["First of a thread", "Second"] })).toBe("First of a thread");
    expect(postTitle({})).toBeNull();
  });
  it("reads the copy a publication sent", () => {
    expect(contentTitle({ format: "post", copy: { text: "Foodie Friday is here" } })).toBe("Foodie Friday is here");
    expect(contentTitle({ format: "post" })).toBeNull();
    expect(contentTitle(null)).toBeNull();
  });
});

describe("postsByExternalId", () => {
  it("maps the platform's post id to the post in the Studio", () => {
    const found = postsByExternalId([
      { external_id: "li-1", adaptation_id: "a1", content: { copy: { text: "Hello" } } },
      { external_id: null, adaptation_id: "a2", content: {} },
    ]);
    expect(found.get("li-1")).toEqual({ adaptation: "a1", title: "Hello" });
    expect(found.size).toBe(1);
  });
});

describe("overviewEmpty", () => {
  const demo = { data_realm: "demo", last_synced_at: "2026-12-21T10:00:00Z", status: "active" };
  const live = { data_realm: "live", last_synced_at: null, status: "active" };
  it("asks to connect an account when there is none", () => {
    expect(overviewEmpty("live", []).title).toBe("No numbers to compare yet");
    expect(overviewEmpty("live", [{ ...live, status: "revoked" }]).next).toBe("accounts");
  });
  it("points to Sample when only practice accounts are connected", () => {
    const empty = overviewEmpty("live", [demo]);
    expect(empty.title).toBe("Only sample numbers so far");
    expect(empty.next).toBe("sample");
    expect(empty.body).not.toContain("Connect an account or upload");
  });
  it("says real accounts have not been read yet, or have nothing for these days", () => {
    expect(overviewEmpty("live", [live]).title).toBe("Your accounts have not been read yet");
    expect(overviewEmpty("live", [{ ...live, last_synced_at: "2026-12-21T10:00:00Z" }]).title).toBe(
      "No readings for these days yet",
    );
  });
  it("words the Sample side by its practice accounts", () => {
    expect(overviewEmpty("demo", [live]).next).toBe("real");
    expect(overviewEmpty("demo", [demo]).title).toBe("No sample readings for these days");
  });
});
