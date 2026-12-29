import { NextRequest } from "next/server";
import { beforeAll, describe, expect, it, vi } from "vitest";

import {
  RESUME_COOKIE,
  RESUME_FLAG,
  RESUME_MAX_AGE_MS,
  belongsHere,
  comesBackOn,
  formIdentity,
  isOldPageError,
  parseEntry,
  restoredNote,
  resumeChunkName,
  typedFields,
  wasReloaded,
  type ResumeEntry,
} from "@/lib/form-resume";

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

  it("reads only well-formed entries", () => {
    expect(parseEntry(entry())).toEqual(entry());
    expect(parseEntry(entry({ submitter: ["intent", "sent"] }))?.submitter).toEqual(["intent", "sent"]);
    expect(parseEntry({ ...entry(), reason: "other" })).toBeNull();
    expect(parseEntry({ ...entry(), path: "https://elsewhere.test/x" })).toBeNull();
    expect(parseEntry({ ...entry(), fields: [["a", 1]] })).toBeNull();
    expect(parseEntry("nope")).toBeNull();
    expect(parseEntry(null)).toBeNull();
  });

  it("belongs only to the same form on the same page, for ten minutes", () => {
    const e = entry();
    expect(belongsHere(e, "/o/1/b/2/autonomy", identity, 1_000_500)).toBe(true);
    expect(belongsHere(e, "/o/1/b/2/pauses", identity, 1_000_500)).toBe(false);
    expect(belongsHere(e, "/o/1/b/2/autonomy", formIdentity("Save: Ask first", []), 1_000_500)).toBe(false);
    expect(belongsHere(e, "/o/1/b/2/autonomy", identity, 1_000_000 + RESUME_MAX_AGE_MS + 1)).toBe(false);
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

describe("the web server keeps the form in a sealed cookie", () => {
  let POST: (request: NextRequest) => Promise<Response>;
  beforeAll(async () => {
    vi.stubEnv("MOS_SESSION_SECRET", "s".repeat(40));
    vi.stubEnv("MOS_WEB_URL", "https://app.test");
    ({ POST } = await import("@/app/form-resume/route"));
  });
  const call = (body: unknown, cookie = "", origin = "https://app.test") =>
    POST(
      new NextRequest("https://app.test/form-resume", {
        method: "POST",
        headers: { "content-type": "application/json", origin, cookie },
        body: JSON.stringify(body),
      }),
    );
  const cookieOf = (response: Response) =>
    response.headers
      .getSetCookie()
      .map((c) => c.split(";")[0]!)
      .join("; ");

  it("keeps it httpOnly, gives it back once to the same form, and refuses other sites", async () => {
    const kept = await call({ keep: { ...entry(), at: Date.now() } });
    expect(await kept.json()).toEqual({ kept: true });
    const setCookies = kept.headers.getSetCookie();
    // Sent only to the route that keeps it, split when long (test/form-keep.test.ts).
    const sealed = setCookies.find((c) => c.startsWith(`${resumeChunkName(0)}=`) && !c.startsWith(`${resumeChunkName(0)}=;`))!;
    expect(sealed).toMatch(/Path=\/form-resume/);
    expect(sealed).toMatch(/HttpOnly/i);
    // The typed words are not readable in the cookie.
    expect(sealed).not.toContain("Pilot");
    expect(setCookies.find((c) => c.startsWith(`${RESUME_FLAG}=1`))).not.toMatch(/HttpOnly/i);
    const jar = cookieOf(kept);

    const other = await call({ take: { path: "/o/1/b/2/pauses", identity } }, jar);
    expect(await other.json()).toEqual({ entry: null });
    const mine = await call({ take: { path: "/o/1/b/2/autonomy", identity } }, jar);
    expect((await mine.json()).entry.fields).toEqual(entry().fields);
    expect(mine.headers.getSetCookie().some((c) => c.startsWith(`${resumeChunkName(0)}=;`))).toBe(true);
    expect(mine.headers.getSetCookie().some((c) => c.startsWith(`${RESUME_COOKIE}=;`))).toBe(true);

    expect((await call({ keep: entry() }, "", "https://elsewhere.test")).status).toBe(403);
    expect((await call({ keep: { ...entry(), reason: "x" } })).status).toBe(422);
  });

  it("gives words kept for a Refresh back only on a reload, and forgets them when asked", async () => {
    const kept = await call({ keep: { ...entry({ reason: "refresh" }), at: Date.now() } });
    expect(await kept.json()).toEqual({ kept: true });
    const jar = cookieOf(kept);
    const here = { path: "/o/1/b/2/autonomy", identity };

    const reload = await call({ take: { ...here, reloaded: true } }, jar);
    expect((await reload.json()).entry).toMatchObject({ reason: "refresh", fields: entry().fields });

    // A later visit (not a reload) starts empty, and forgets them.
    const visit = await call({ take: here }, cookieOf(await call({ keep: { ...entry({ reason: "refresh" }), at: Date.now() } })));
    expect(await visit.json()).toEqual({ entry: null });
    expect(visit.headers.getSetCookie().some((c) => c.startsWith(`${resumeChunkName(0)}=;`))).toBe(true);

    // Saved (or typed away): forgotten.
    const again = cookieOf(await call({ keep: { ...entry({ reason: "refresh" }), at: Date.now() } }));
    const forgot = await call({ forget: here }, again);
    expect(forgot.headers.getSetCookie().some((c) => c.startsWith(`${resumeChunkName(0)}=;`))).toBe(true);

    // A form kept for confirming it's you is not dropped by a forget.
    const stepUp = cookieOf(await call({ keep: { ...entry(), at: Date.now() } }));
    const kept2 = await call({ forget: here }, stepUp);
    expect(kept2.headers.getSetCookie()).toEqual([]);
  });
});

describe("keeping unsaved words for a Refresh", () => {
  it("comes back on a reload only; the other reasons on any arrival", () => {
    expect(comesBackOn("refresh", true)).toBe(true);
    expect(comesBackOn("refresh", false)).toBe(false);
    expect(comesBackOn("step_up", false)).toBe(true);
    expect(parseEntry(entry({ reason: "refresh" }))?.reason).toBe("refresh");
  });

  it("tells a reload from other arrivals", () => {
    const clock = (type: string) => ({ getEntriesByType: () => [{ type }] as unknown as PerformanceEntryList });
    expect(wasReloaded(clock("reload"))).toBe(true);
    expect(wasReloaded(clock("navigate"))).toBe(false);
    expect(wasReloaded(clock("back_forward"))).toBe(false);
    expect(wasReloaded(undefined)).toBe(false);
  });

  it("says the words are back and not saved yet", () => {
    expect(restoredNote("refresh")).toMatch(/not saved yet/);
    expect(restoredNote("refresh", { files: true })).toMatch(/Choose the file again/);
  });
});
