import { describe, expect, it } from "vitest";

import { HASHED, markHashed } from "@/lib/hash-highlight";

function fakeDoc(ids: string[]) {
  const els = new Map(ids.map((id) => [id, new Map<string, string>()]));
  const node = (attrs: Map<string, string>) => ({
    setAttribute: (n: string, v: string) => void attrs.set(n, v),
    removeAttribute: (n: string) => void attrs.delete(n),
  });
  return {
    els,
    getElementById: (id: string) => (els.has(id) ? node(els.get(id)!) : null),
    querySelectorAll: () => [...els.values()].filter((a) => a.has(HASHED)).map(node),
  };
}

describe("the item a link points at", () => {
  it("is marked after client navigation, and only that one (W2-14)", () => {
    const doc = fakeDoc(["comment-a", "comment-b"]);
    expect(markHashed(doc, "#comment-a")).toBe(true);
    expect(doc.els.get("comment-a")!.get(HASHED)).toBe("true");
    expect(markHashed(doc, "#comment-b")).toBe(true);
    expect(doc.els.get("comment-a")!.has(HASHED)).toBe(false);
    expect(doc.els.get("comment-b")!.get(HASHED)).toBe("true");
    expect(markHashed(doc, "")).toBe(false);
    expect(doc.els.get("comment-b")!.has(HASHED)).toBe(false);
    expect(markHashed(doc, "#missing")).toBe(false);
    expect(markHashed(doc, "#%E0%A4")).toBe(false);
  });
});
