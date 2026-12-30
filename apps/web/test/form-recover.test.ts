import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { afterEach, describe, expect, it, vi } from "vitest";

import { putBackAll, type Restorable } from "@/lib/form-put-back";
import {
  ARRIVAL_MS,
  SIGN_IN_AGAIN,
  UPDATED_RELOADING_KEPT,
  forgetForRefresh,
  keepForRefresh,
  keepTyped,
  onArrival,
  recoverFrom,
  sinceArrival,
} from "@/lib/form-recover";
import { NOT_KEPT, type ResumeEntry } from "@/lib/form-resume";
import { arrive, arrivedAt } from "@/lib/page-arrival";

const entry = (reason: ResumeEntry["reason"]): ResumeEntry => ({
  reason,
  path: "/o/o1/b/b1/studio",
  identity: "box",
  fields: [["words", "A winter post"]],
  at: Date.now(),
});
const redirect = (to: string) => Object.assign(new Error("NEXT_REDIRECT"), { digest: `NEXT_REDIRECT;push;${to};307;` });

function keeps(kept: boolean) {
  const calls: unknown[] = [];
  vi.stubGlobal("fetch", async (_url: string, init: { body: string }) => {
    calls.push(JSON.parse(init.body));
    return new Response(JSON.stringify({ kept }), { status: 200 });
  });
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("a save whose sign-in ended, outside ActionForm too (r6-03)", () => {
  it("keeps what was typed and signs in again with the whole page, back to this page", async () => {
    const calls = keeps(true);
    const go = { reload: vi.fn(), assign: vi.fn() };
    const leaving = vi.fn();
    const said = await recoverFrom(redirect("/auth/login?returnTo=%2Fo"), {
      entryOf: entry,
      here: "/o/o1/b/b1/studio?make=post",
      leaving,
      go,
    });
    expect(said).toBe(SIGN_IN_AGAIN);
    expect(calls).toEqual([{ keep: expect.objectContaining({ reason: "sign_in", fields: [["words", "A winter post"]] }) }]);
    expect(go.assign).toHaveBeenCalledWith("/auth/login?returnTo=%2Fo%2Fo1%2Fb%2Fb1%2Fstudio%3Fmake%3Dpost");
    expect(leaving).toHaveBeenCalled();
    expect(go.reload).not.toHaveBeenCalled();
  });

  it("an app update keeps the words and reloads; when they cannot be kept the page stays", async () => {
    const update = Object.assign(new Error("Server Action abc was not found on the server"), {});
    keeps(true);
    const go = { reload: vi.fn(), assign: vi.fn() };
    expect(await recoverFrom(update, { entryOf: entry, here: "/x", go })).toBe(UPDATED_RELOADING_KEPT);
    expect(go.reload).toHaveBeenCalledOnce();
    keeps(false);
    const stay = { reload: vi.fn(), assign: vi.fn() };
    expect(await recoverFrom(update, { entryOf: entry, here: "/x", go: stay })).toBe(NOT_KEPT.update);
    expect(stay.reload).not.toHaveBeenCalled();
  });

  it("leaves other failures to the caller and passes Next's other moves on", async () => {
    const go = { reload: vi.fn(), assign: vi.fn() };
    expect(await recoverFrom(new TypeError("Failed to fetch"), { entryOf: entry, here: "/x", go })).toBeNull();
    await expect(recoverFrom(redirect("/o/o1/suspended"), { entryOf: entry, here: "/x", go })).rejects.toThrow();
    expect(go.assign).not.toHaveBeenCalled();
  });
});

describe("what is kept changes one request at a time (30 Dec 2026)", () => {
  /** The web server as it is: whichever answer lands last is what the browser holds. */
  function server(slow: (body: string) => number) {
    const held: { reason: string | null } = { reason: null };
    vi.stubGlobal("fetch", async (_url: string, init: { body: string }) => {
      const body = JSON.parse(init.body) as { keep?: { reason: string } };
      await new Promise((r) => setTimeout(r, slow(init.body)));
      held.reason = body.keep?.reason ?? null;
      return new Response(JSON.stringify({ kept: true }), { status: 200 });
    });
    return held;
  }

  it("a save on its way to be confirmed is not lost to words kept for a Refresh just before it", async () => {
    const held = server((body) => (body.includes('"refresh"') ? 40 : 1));
    await Promise.all([keepForRefresh(entry("refresh")), keepTyped(entry("step_up"))]);
    expect(held.reason).toBe("step_up");
  });

  it("nor to forgetting them just before it, and one that fails does not hold up the next", async () => {
    const held = server((body) => (body.includes('"forget"') ? 40 : 1));
    await Promise.all([forgetForRefresh("/x", "box"), keepTyped(entry("step_up"))]);
    expect(held.reason).toBe("step_up");
    vi.stubGlobal("fetch", async () => Promise.reject(new TypeError("Failed to fetch")));
    expect(await keepForRefresh(entry("refresh"))).toBe(false);
    server(() => 1);
    expect(await keepTyped(entry("step_up"))).toBe(true);
  });
});

describe("a kept form comes back only where the person was typing (r6-01)", () => {
  it("only into a form that showed as the page arrived, not one opened later from a button", () => {
    expect(onArrival(500)).toBe(true);
    expect(onArrival(ARRIVAL_MS)).toBe(true);
    expect(onArrival(ARRIVAL_MS + 1)).toBe(false);
    expect(onArrival(5 * 60_000)).toBe(false);
  });

  it("counts from when the page was there, so a slow page still saves after the confirmation", () => {
    const clock = (now: number, loadEventEnd: number) => ({
      now: () => now,
      getEntriesByType: () => [{ loadEventEnd }] as unknown as PerformanceEntryList,
    });
    // The page's text still arriving after 40 s, its scripts still on their way after 22 s, and
    // ready 1 s ago after a slow start of either kind: the page has just arrived.
    expect(onArrival(sinceArrival(clock(40_000, 0), 900))).toBe(true);
    expect(onArrival(sinceArrival(clock(22_500, 106), null))).toBe(true);
    expect(onArrival(sinceArrival(clock(46_000, 45_000), 900))).toBe(true);
    expect(onArrival(sinceArrival(clock(46_000, 106), 45_000))).toBe(true);
    // A form opened from a button long after the page was there is not the form that was left.
    expect(onArrival(sinceArrival(clock(45_000 + ARRIVAL_MS + 1, 45_000), 900))).toBe(false);
    expect(onArrival(sinceArrival(clock(45_000 + ARRIVAL_MS + 1, 106), 45_000))).toBe(false);
  });

  it("counts again on the page a sign-in screen led to, and on no other move inside the app", () => {
    arrive("/auth/dev", null, 900);
    expect(arrivedAt()).toBe(900);
    // The confirmation leads back to the page without loading a new document.
    arrive("/o/acme/b/main/sales", "/auth/dev", 23_000);
    expect(arrivedAt()).toBe(23_000);
    // Going on to another page of the app, or the same page shown again, is not coming back.
    arrive("/o/acme/b/main/contacts", "/o/acme/b/main/sales", 60_000);
    arrive("/o/acme/b/main/contacts", "/o/acme/b/main/contacts", 61_000);
    expect(arrivedAt()).toBe(23_000);
    arrive("/o/acme/b/main/sales", "/sign-in", 70_000);
    expect(arrivedAt()).toBe(70_000);
  });

  it("stops putting back as soon as the person types between two rounds", async () => {
    const field: Restorable = { tagName: "INPUT", type: "email", name: "email", value: "" };
    const extra: Restorable = { tagName: "INPUT", type: "text", name: "note", value: "" };
    let shown = false;
    const elements = () => (shown ? [field, extra] : [field]);
    await putBackAll(
      elements,
      [
        ["email", "old@example.test"],
        ["note", "old note"],
      ],
      async () => {
        // The first round showed one more field; then the person typed a new address.
        shown = true;
        field.value = "new@example.test";
      },
      () => JSON.stringify(elements().map((e) => e.value)),
    );
    expect(field.value).toBe("new@example.test");
    expect(extra.value).toBe("");
  });

  it("ActionForm takes a kept form only on arrival and never over typing done since it showed", () => {
    const form = readFileSync(fileURLToPath(new URL("../components/action-form.tsx", import.meta.url)), "utf8");
    expect(form).toMatch(/if \(!somethingKept\(\) \|\| !onArrival\(\)\)/);
    // Typing since it showed wins; a choice the address put back (page-place.tsx) is not typing.
    expect(form).toMatch(/if \(wordsOf\(form\) !== baselineWords\.current\) return;/);
    expect(form).toContain("() => snapshot(form))");
  });
});

describe("the Studio's own forms share ActionForm's handling (r6-02, r6-03)", () => {
  const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");
  const box = read("../components/create-box.tsx");
  const shoot = read("../app/o/[org]/b/[brand]/studio/photo/photo-shoot.tsx");
  const post = read("../app/o/[org]/b/[brand]/studio/photo/post-from-picture.tsx");

  it("the Studio box asks before Refresh loses typed words, and keeps them through a sign-in", () => {
    expect(box).toContain("useLeaveWarning(");
    expect(box).toContain("recoverFrom(error");
    // Words kept for a Refresh come back on a reload only (lib/form-resume.ts `refresh`).
    expect(box).toMatch(/takeTyped\(pathname, identity, wasReloaded\(\)\)/);
    expect(box).toContain("useRefreshKeep(");
    // Never puts the kept words over words typed since the page came back.
    expect(box).toMatch(/if \(now !== \(early\.words \?\? initialWords\)\) return now;/);
  });

  it("the photo shoot and a post from a picture sign in again with the whole page", () => {
    expect(shoot).toContain("recoverFrom(error");
    expect(shoot).toContain("touched.current");
    expect(shoot).toContain("useRefreshKeep(");
    expect(shoot).toMatch(/takeTyped\(pathname, PHOTO_SHOOT_IDENTITY, wasReloaded\(\)\)/);
    expect(post).toContain("recoverFrom(error");
  });
});
