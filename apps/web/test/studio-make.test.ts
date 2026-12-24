import { beforeEach, describe, expect, it, vi } from "vitest";

// The Studio's creation box action, against a stand-in API: what it sends and what it takes back.
const calls: { method: string; url: string; body?: unknown }[] = [];
let failCalendar = false;
let videoEnds: string | null = null;

vi.mock("next/cache", () => ({ revalidatePath: () => undefined }));
vi.mock("next/navigation", () => ({ redirect: () => undefined }));
vi.mock("@/lib/api", () => ({
  api: async () => ({
    POST: async (url: string, init: { body?: unknown }) => {
      calls.push({ method: "POST", url, body: init.body });
      if (url.endsWith("/calendar-entries") && failCalendar) {
        return { error: { code: "invalid_request", title: "Request validation failed", status: 422 } };
      }
      if (url.endsWith("/assets/videos")) {
        return { data: { asset: { id: "a", title: "A boat" }, job: { id: "j", status: "queued", error_kind: null }, reused: false, version: null } };
      }
      return { data: { id: `id-${calls.length}`, asset: { id: "a", title: "T" }, reused: false, version: null } };
    },
    GET: async (url: string) => {
      calls.push({ method: "GET", url });
      // The goal list (for the post's number to track) and the inspirations list.
      if (url.endsWith("/objectives") || url.endsWith("/inspirations")) return { data: [] };
      return { data: { id: "j", status: videoEnds ?? "running", error_kind: videoEnds === "unavailable" ? "overloaded" : null } };
    },
    DELETE: async (url: string) => {
      calls.push({ method: "DELETE", url });
      return { data: {} };
    },
  }),
}));

const { makeFromBox } = await import("@/app/o/[org]/b/[brand]/studio/actions");

function post(words: string, links: string[] = []) {
  const form = new FormData();
  form.set("make", "post");
  form.set("words", words);
  form.set("placement", "instagram/feed_post");
  form.set("date", "2027-01-05");
  form.set("objective_id", "goal-1");
  for (const l of links) form.append("links", l);
  return form;
}

describe("the Studio creation box action", () => {
  beforeEach(() => {
    calls.length = 0;
    failCalendar = false;
    videoEnds = null;
  });

  it("sends the words whole, and refuses more than a post keeps instead of cutting them", async () => {
    const words = "Sentence. ".repeat(99).trim();
    expect((await makeFromBox("o", "b", {}, post(words))).ok).toBeTruthy();
    const note = calls.find((c) => c.url.endsWith("/inspirations"))?.body as { note: string };
    expect(note.note).toBe(words);

    calls.length = 0;
    const long = `${"x".repeat(3600)} FINAL: price must be 499.`;
    const refused = await makeFromBox("o", "b", {}, post(long));
    expect(refused.error).toMatch(/Keep it to 1,000 characters for a post/);
    expect(calls).toHaveLength(0);
  });

  it("sends a picture's words whole, up to what a prompt takes", async () => {
    const form = new FormData();
    form.set("make", "picture");
    form.set("words", "y".repeat(1999));
    await makeFromBox("o", "b", {}, form);
    const body = calls.find((c) => c.url.endsWith("/assets/generations"))?.body as { prompt: string };
    expect(body.prompt).toHaveLength(1999);
  });

  it("names the post without cutting an emoji in half", async () => {
    await makeFromBox("o", "b", {}, post(`Book ${"a".repeat(294)}😀 more words after it.`));
    const entry = calls.find((c) => c.url.endsWith("/calendar-entries"))?.body as { topic: string };
    expect(entry.topic.isWellFormed()).toBe(true);
  });

  it("takes back the inspirations it made when the post cannot go on the calendar", async () => {
    failCalendar = true;
    const result = await makeFromBox("o", "b", {}, post("A post about our monsoon menu. Show the new thali and its price.", ["https://example.com/menu"]));
    expect(result.error).toBeTruthy();
    const made = calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspirations")).length;
    expect(made).toBe(2);
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(2);
  });

  it("says a video could not be started instead of \"Started\"", async () => {
    const form = () => {
      const f = new FormData();
      f.set("make", "video");
      f.set("words", "A boat at night");
      return f;
    };
    expect((await makeFromBox("o", "b", {}, form())).ok).toMatch(/^Started "A boat"/);
    videoEnds = "unavailable";
    const ended = await makeFromBox("o", "b", {}, form());
    expect(ended.ok).toBeUndefined();
    expect(ended.error).toBe(
      "The video could not be started. The video maker is not available right now. Try again in a few minutes. Nothing was charged.",
    );
  });
});
