import { describe, expect, it } from "vitest";

import { RESUME_KEY, RESUME_MAX_AGE_MS, formIdentity, isOldPageError, saveResume, takeResume, typedFields, type ResumeEntry } from "@/lib/form-resume";

function memory() {
  const map = new Map<string, string>();
  return {
    map,
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => void map.set(k, v),
    removeItem: (k: string) => void map.delete(k),
  };
}

const identity = formIdentity("Save: Ask first", [
  ["level", "3"],
  ["preview_hash", "abc"],
]);
const entry = (over: Partial<ResumeEntry> = {}): ResumeEntry => ({
  reason: "step_up",
  path: "/o/1/b/2/autonomy",
  identity,
  fields: [
    ["reason", "Pilot"],
    ["acknowledge", "on"],
  ],
  at: 1_000_000,
  ...over,
});

describe("keeping a form across a reload", () => {
  it("tells forms apart by their button and hidden fields, in any order", () => {
    expect(formIdentity("Save", [["a", "1"], ["b", "2"]])).toBe(formIdentity("Save", [["b", "2"], ["a", "1"]]));
    expect(formIdentity("Save", [["a", "1"]])).not.toBe(formIdentity("Save", [["a", "2"]]));
    expect(formIdentity("Save", [])).not.toBe(formIdentity("Approve", []));
  });

  it("keeps typed text and ticks, never hidden fields or files", () => {
    const file = new File(["x"], "x.txt");
    const kept = typedFields(
      [
        ["reason", "Pilot"],
        ["acknowledge", "on"],
        ["preview_hash", "abc"],
        ["upload", file],
      ],
      new Set(["preview_hash"]),
    );
    expect(kept).toEqual([
      ["reason", "Pilot"],
      ["acknowledge", "on"],
    ]);
  });

  it("gives the entry back once, to the same form on the same page", () => {
    const store = memory();
    saveResume(store, entry());
    expect(takeResume(store, "/o/1/b/2/pauses", identity, 1_000_500)).toBeNull();
    expect(takeResume(store, "/o/1/b/2/autonomy", formIdentity("Save: Ask first", []), 1_000_500)).toBeNull();
    // Another form's entry stays for that form.
    expect(store.map.has(RESUME_KEY)).toBe(true);
    expect(takeResume(store, "/o/1/b/2/autonomy", identity, 1_000_500)?.fields).toEqual(entry().fields);
    expect(takeResume(store, "/o/1/b/2/autonomy", identity, 1_000_600)).toBeNull();
  });

  it("drops old or broken entries", () => {
    const store = memory();
    saveResume(store, entry());
    expect(takeResume(store, "/o/1/b/2/autonomy", identity, 1_000_000 + RESUME_MAX_AGE_MS + 1)).toBeNull();
    expect(store.map.has(RESUME_KEY)).toBe(false);
    store.setItem(RESUME_KEY, "{not json");
    expect(takeResume(store, "/o/1/b/2/autonomy", identity, 1_000_500)).toBeNull();
    expect(store.map.has(RESUME_KEY)).toBe(false);
    store.setItem(RESUME_KEY, JSON.stringify({ ...entry(), reason: "other" }));
    expect(takeResume(store, "/o/1/b/2/autonomy", identity, 1_000_500)).toBeNull();
  });

  it("keeps the button pressed when it had its own value", () => {
    const store = memory();
    saveResume(store, entry({ submitter: ["intent", "sent"] }));
    expect(takeResume(store, "/o/1/b/2/autonomy", identity, 1_000_500)?.submitter).toEqual(["intent", "sent"]);
  });

  it("knows Next.js's message for a save from an older version of the app", () => {
    const old = new Error('Server Action "78c4b2" was not found on the server. \nRead more: https://nextjs.org/docs/messages/failed-to-find-server-action');
    expect(isOldPageError(old)).toBe(true);
    const named = new Error("x");
    named.name = "UnrecognizedActionError";
    expect(isOldPageError(named)).toBe(true);
    expect(isOldPageError(new Error("Network down"))).toBe(false);
    expect(isOldPageError("Server Action x was not found on the server")).toBe(false);
  });
});
