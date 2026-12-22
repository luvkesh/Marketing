import { describe, expect, it } from "vitest";

import { changedMeanwhile, expectedVersion } from "@/lib/edit-conflict";

function form(entries: Record<string, string>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(entries)) f.set(k, v);
  return f;
}

describe("edit conflicts (t3-1)", () => {
  it("reads the version the form was loaded with", () => {
    expect(expectedVersion(form({ expected_version: "7" }))).toBe(7);
    expect(expectedVersion(form({ expected_version: "0" }))).toBe(0);
    expect(expectedVersion(form({}))).toBeUndefined();
    expect(expectedVersion(form({ expected_version: "-1" }))).toBeUndefined();
    expect(expectedVersion(form({ expected_version: "x" }))).toBeUndefined();
  });

  it("says in plain words that someone else saved meanwhile", () => {
    const problem = { type: "about:blank", title: "conflict", status: 409, code: "version_conflict" };
    expect(changedMeanwhile(problem, "goal")).toBe(
      "Someone changed this goal while you were editing. Reload to see their changes.",
    );
    expect(changedMeanwhile({ ...problem, code: "conflict" }, "goal")).toBeNull();
    expect(changedMeanwhile(new Error("x"), "goal")).toBeNull();
  });
});
