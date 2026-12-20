import { describe, expect, it } from "vitest";

import { highlight, previewKind, previewParts } from "@/lib/post-preview";

describe("previewKind", () => {
  it("picks a layout by where the piece goes out", () => {
    expect(previewKind("linkedin", "post")).toBe("social");
    expect(previewKind("instagram", "carousel")).toBe("media_first");
    expect(previewKind("x", "thread")).toBe("thread");
    expect(previewKind("whatsapp", "broadcast")).toBe("chat");
    expect(previewKind("email", "newsletter")).toBe("email");
    expect(previewKind("website", "blog_post")).toBe("page");
    expect(previewKind("youtube", "short")).toBe("video");
  });
});

describe("previewParts", () => {
  it("finds the title and body whatever the format calls them", () => {
    expect(previewParts({ subject: "Monsoon deals", text: "Hello" })).toMatchObject({ title: "Monsoon deals", body: "Hello" });
    expect(previewParts({ title: "Hills", description: "A short flight away", tags: ["monsoon", "#hills"] })).toMatchObject({
      title: "Hills",
      body: "A short flight away",
      tags: ["monsoon", "#hills"],
    });
  });
  it("keeps a thread's posts apart", () => {
    expect(previewParts({ posts: ["One", "Two"] }).posts).toEqual(["One", "Two"]);
  });
});

describe("highlight", () => {
  it("marks hashtags, mentions and links, and keeps every character", () => {
    const parts = highlight("Hills await #monsoon with @aertrip at https://example.com/x now");
    expect(parts.filter((p) => p.marked).map((p) => p.text)).toEqual(["#monsoon", "@aertrip", "https://example.com/x"]);
    expect(parts.map((p) => p.text).join("")).toBe("Hills await #monsoon with @aertrip at https://example.com/x now");
  });
  it("leaves plain text alone", () => {
    expect(highlight("No tags here")).toEqual([{ text: "No tags here", marked: false }]);
  });
});
