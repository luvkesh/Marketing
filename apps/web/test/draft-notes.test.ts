import { describe, expect, it } from "vitest";

import { type DraftNote, applicable, noteFieldLabel, noteFields, noteStatus, segments } from "@/lib/draft-notes";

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
});
