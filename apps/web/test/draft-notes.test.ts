import { describe, expect, it } from "vitest";

import { type DraftNote, type NoteRun, applicable, failedWhy, noteFieldLabel, noteFields, noteStatus, runMessage, segments } from "@/lib/draft-notes";

const note = (over: Partial<DraftNote>): DraftNote =>
  ({ id: "n1", kind: "suggestion", status: "open", quote: "Five", replacement: "Six", fits: true, ...over }) as DraftNote;

describe("draft notes", () => {
  it("names fields in plain words, list items from 1", () => {
    expect(noteFieldLabel("master_content", "core_message")).toBe("Main message");
    expect(noteFieldLabel("channel_adaptation", "posts[1]")).toMatch(/ 2$/);
    expect(noteFields("channel_adaptation", { text: "Hi", posts: ["a", "b"], empty: "" }).map((f) => f.field)).toEqual([
      "text",
      "posts[0]",
      "posts[1]",
    ]);
  });

  it("marks each open note's passage once and leaves overlaps and missing passages plain", () => {
    const text = "Five hill stations, five hours away.";
    expect(segments(text, [])).toEqual([{ text }]);
    expect(
      segments(text, [
        { id: "a", quote: "hill stations" },
        { id: "b", quote: "stations, five" },
        { id: "c", quote: "Five" },
        { id: "d", quote: "monsoon" },
      ]),
    ).toEqual([
      { text: "Five", noteId: "c" },
      { text: " " },
      { text: "hill stations", noteId: "a" },
      { text: ", five hours away." },
    ]);
  });

  it("says where a note stands and which suggestions can go in", () => {
    expect(noteStatus(note({ status: "applied", applied_in_id: "v2" }), { v2: 2 }).label).toBe("Changed in version 2");
    expect(noteStatus(note({ fits: false }), {}).label).toBe("Text has changed");
    expect(noteStatus(note({ status: "dismissed" }), {}).label).toBe("Set aside");
    const list = [note({}), note({ id: "n2", fits: false }), note({ id: "n3", kind: "comment", fits: null })];
    expect(applicable(list).map((n) => n.id)).toEqual(["n1"]);
  });

  it("says what the AI writer did with the notes the last time it was asked", () => {
    const run = (over: Partial<NoteRun>): NoteRun => ({
      id: "r1",
      subject_type: "master_content",
      version_id: "v1",
      note_ids: ["n1", "n2", "n3"],
      status: "done",
      result_version_id: "v2",
      outcome: { n1: "applied", n2: "answered", n3: "left: the words to change were no longer in the text exactly once" },
      reason: null,
      agent_execution_id: "e1",
      requested_by: "u1",
      created_at: "2026-12-19T10:00:00Z",
      finished_at: "2026-12-19T10:01:00Z",
      ...over,
    });
    expect(runMessage(undefined, {})).toBeNull();
    expect(runMessage(run({}), { v2: 2 })?.text).toBe(
      "The AI writer made 1 change, answered 1 note, left 1 for you. Its changes are in version 2, which went for checks.",
    );
    expect(runMessage(run({ outcome: { n2: "answered" }, result_version_id: null }), {})?.text).toBe("The AI writer answered 1 note.");
    expect(runMessage(run({ status: "working" }), {})?.working).toBe(true);
    expect(runMessage(run({ status: "failed", reason: "no_output" }), {})?.tone).toBe("warning");
    // r2 F11: a failure says why in plain words and what to do next.
    expect(runMessage(run({ status: "failed", reason: "The AI could not handle the notes. validation_failed" }), {})?.text).toBe(
      "The AI writer could not handle the notes this time: it gave no answer it could use. Nothing was changed and your notes are still open: ask it again, or make the changes yourself.",
    );
    expect(failedWhy("The draft and its notes do not fit the note editor's input.")).toBe(
      "the text and its notes were too long for it to take in at once",
    );
  });
});
