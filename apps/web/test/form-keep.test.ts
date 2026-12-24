import { runInNewContext } from "node:vm";

import { NextRequest } from "next/server";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { EARLY_PRESS_SCRIPT } from "@/lib/early-press";
import {
  NOT_KEPT,
  RESUME_CHUNK_SIZE,
  RESUME_CHUNKS,
  RESUME_FLAG,
  brokenSaveMessage,
  earlyEntry,
  formIdentity,
  isNavigationError,
  isSignInAgain,
  parseEntry,
  pickedFields,
  redirectTarget,
  resumeBudget,
  resumeChunkName,
  restoredNote,
  signInHere,
  splitSealed,
} from "@/lib/form-resume";

/**
 * Forms never lose what was typed and never mislead (rough-conditions hunt, 2026-12-22):
 * t2-1, t2-2, t2-3, t3-2, t3-7, t3-8, t3-11. The browser side is in e2e/form-keep.spec.ts.
 */

describe("telling a form apart when a picker changed its hidden field (t3-7)", () => {
  it("names only the hidden fields that changed since the form showed", () => {
    const atMount: [string, string][] = [
      ["brand_id", "b1"],
      ["places", ""],
      ["currency", "INR"],
    ];
    expect(pickedFields(atMount, atMount)).toEqual([]);
    expect(
      pickedFields(atMount, [
        ["brand_id", "b1"],
        ["places", "IN-AR, IN-MH"],
        ["currency", "INR"],
      ]),
    ).toEqual([["places", "IN-AR, IN-MH"]]);
  });

  it("keeps picks and the 'file chosen' mark in an entry, and nothing malformed", () => {
    const entry = { reason: "update", path: "/o/1", identity: "x", fields: [], at: 1, picked: [["places", "IN-AR"]], files: true };
    expect(parseEntry(entry)).toMatchObject({ picked: [["places", "IN-AR"]], files: true });
    expect(parseEntry({ ...entry, picked: [["places", 3]] })).toBeNull();
    expect(parseEntry({ ...entry, reason: "sign_in" })?.reason).toBe("sign_in");
    expect(parseEntry({ ...entry, reason: "early" })?.reason).toBe("early");
  });
});

describe("what the form says once what was typed is back", () => {
  it("asks to choose a file again (t3-11) and to pick again when a pick could not come back", () => {
    expect(restoredNote("update")).toMatch(/What you typed is back: press the button again\.$/);
    expect(restoredNote("update", { files: true })).toMatch(/Choose the file again/);
    expect(restoredNote("update", { unpicked: true })).toMatch(/pick them again/);
    expect(restoredNote("sign_in")).toMatch(/signed in again/);
    expect(restoredNote("early")).toBeNull();
    expect(restoredNote("early", { files: true })).toMatch(/Choose the file again/);
    expect(restoredNote("step_up")).toMatch(/not saved yet/);
  });

  it("says how not to lose a form too long to keep", () => {
    expect(NOT_KEPT.update).toMatch(/Copy it somewhere safe/);
  });
});

describe("a save that breaks on the way (t1-1, t3-2)", () => {
  const redirect = (url: string) => Object.assign(new Error("NEXT_REDIRECT"), { digest: `NEXT_REDIRECT;push;${url};307;` });

  it("reads where Next.js's redirect goes, and knows the one that signs in again", () => {
    expect(redirectTarget(redirect("/auth/login?returnTo=%2Fo%2F1"))).toBe("/auth/login?returnTo=%2Fo%2F1");
    expect(isSignInAgain(redirectTarget(redirect("/auth/login?returnTo=%2Fo")))).toBe(true);
    expect(isSignInAgain(redirectTarget(redirect("/o/1/b/2/objectives")))).toBe(false);
    expect(isSignInAgain(redirectTarget(new TypeError("Failed to fetch")))).toBe(false);
    expect(isNavigationError(redirect("/o"))).toBe(true);
    expect(isNavigationError(Object.assign(new Error("x"), { digest: "NEXT_HTTP_ERROR_FALLBACK;404" }))).toBe(true);
    expect(isNavigationError(new TypeError("Failed to fetch"))).toBe(false);
  });

  it("comes back to the page with the form, whatever the action named", () => {
    expect(signInHere("/auth/login?returnTo=%2Fo&hint=a%40b.test", "/o/1/b/2/objectives/3?tab=x")).toBe(
      "/auth/login?returnTo=%2Fo%2F1%2Fb%2F2%2Fobjectives%2F3%3Ftab%3Dx&hint=a%40b.test",
    );
  });

  it("tells offline, unreachable and the rest apart", () => {
    expect(brokenSaveMessage(new TypeError("Failed to fetch"), false)).toBe("offline");
    expect(brokenSaveMessage(new TypeError("Failed to fetch"), true)).toBe("unreachable");
    expect(brokenSaveMessage(new Error("An unexpected response was received from the server."), true)).toBe("unknown");
  });
});

describe("long forms (t3-8)", () => {
  it("splits a long sealed form over a few cookies, within what the request may carry", () => {
    const sealed = "x".repeat(RESUME_CHUNK_SIZE * 2 + 10);
    expect(splitSealed(sealed, resumeBudget(0))).toHaveLength(3);
    expect(splitSealed(sealed, resumeBudget(0))!.join("")).toBe(sealed);
    // Many sign-ins already in the request: it does not fit, and the form stays on the page.
    expect(splitSealed(sealed, resumeBudget(9000))).toBeNull();
    expect(splitSealed("x".repeat(RESUME_CHUNK_SIZE * RESUME_CHUNKS + 1), resumeBudget(0))).toBeNull();
  });
});

describe("the web server keeps long and early forms", () => {
  let POST: (request: NextRequest) => Promise<Response>;
  beforeAll(async () => {
    vi.stubEnv("MOS_SESSION_SECRET", "s".repeat(40));
    vi.stubEnv("MOS_WEB_URL", "https://app.test");
    ({ POST } = await import("@/app/form-resume/route"));
  });
  const call = (body: unknown, cookie = "") =>
    POST(
      new NextRequest("https://app.test/form-resume", {
        method: "POST",
        headers: { "content-type": "application/json", origin: "https://app.test", cookie },
        body: JSON.stringify(body),
      }),
    );
  const jarOf = (response: Response) =>
    response.headers
      .getSetCookie()
      .map((c) => c.split(";")[0]!)
      .filter((c) => !c.endsWith("="))
      .join("; ");

  it("keeps 20,000 characters of a brand's style across a reload, sent only to its own route", async () => {
    const words = Array.from({ length: 3000 }, (_, i) => ["our", "voice", "is", "warm", "and", "plain", `travel${i % 97}`][i % 7]).join(" ");
    const long = words.slice(0, 20_000);
    const identity = formIdentity("Save the style|", []);
    const kept = await call({ keep: { reason: "update", path: "/o/1/b/2/guidelines", identity, fields: [["words", long]], at: Date.now() } });
    expect(await kept.json()).toEqual({ kept: true });
    const cookies = kept.headers.getSetCookie();
    const chunk = cookies.find((c) => c.startsWith(`${resumeChunkName(0)}=`) && !c.startsWith(`${resumeChunkName(0)}=;`))!;
    expect(chunk).toMatch(/Path=\/form-resume/);
    expect(chunk).toMatch(/HttpOnly/i);
    expect(cookies.some((c) => c.startsWith(`${RESUME_FLAG}=1`))).toBe(true);
    const back = await call({ take: { path: "/o/1/b/2/guidelines", identity } }, jarOf(kept));
    expect((await back.json()).entry.fields).toEqual([["words", long]]);
  });

  it("answers kept: false when the form cannot fit, so the page does not reload over it", async () => {
    let seed = 42;
    const random = Array.from({ length: 30_000 }, () => {
      seed = (seed * 1103515245 + 12345) % 2 ** 31;
      return String.fromCharCode(33 + (seed % 90));
    }).join("");
    const kept = await call({ keep: { reason: "update", path: "/o/1", identity: "x", fields: [["words", random]], at: Date.now() } });
    expect(await kept.json()).toEqual({ kept: false });
  });

  it("keeps a press made before the page was ready, without its hidden or React fields", async () => {
    const kept = await call({
      early: {
        path: "/o/1/stop",
        mark: "Stop everything|",
        values: [
          ["$ACTION_REF_1", ""],
          ["reason", "Agent posting the wrong prices"],
          ["pause_ads", "on"],
          ["org", "1"],
        ],
        hidden: [
          ["$ACTION_REF_1", ""],
          ["org", "1"],
        ],
        files: false,
      },
    });
    expect(await kept.json()).toEqual({ kept: true });
    const identity = formIdentity("Stop everything|", [["org", "1"]]);
    const back = await call({ take: { path: "/o/1/stop", identity } }, jarOf(kept));
    const { entry } = await back.json();
    expect(entry.reason).toBe("early");
    expect(entry.fields).toEqual([
      ["reason", "Agent posting the wrong prices"],
      ["pause_ads", "on"],
    ]);
  });

  it("refuses an early press that is not one", () => {
    expect(earlyEntry({ path: "/o", mark: 1, values: [], hidden: [] })).toBeNull();
    expect(earlyEntry({ path: "https://x.test", mark: "a", values: [], hidden: [] })).toBeNull();
  });
});

describe("the page's first script, for presses before the page is ready (t2-1, t2-3)", () => {
  type Listener = (event: Record<string, unknown>) => void;
  function load(historyState: unknown = null) {
    const listeners: Record<string, Listener[]> = {};
    const replaced: unknown[] = [];
    const sent: string[] = [];
    const window = {
      history: { state: historyState, replaceState: (...args: unknown[]) => replaced.push(args) },
      location: { href: "https://app.test/o/1/stop", pathname: "/o/1/stop" },
      addEventListener: (type: string, fn: Listener) => (listeners[type] ??= []).push(fn),
      fetch: (_url: string, init: { body: string }) => {
        sent.push(init.body);
        return Promise.resolve();
      },
    };
    class FakeFormData {
      constructor(private form: { fields: [string, string][] }) {}
      forEach(fn: (value: string, name: string) => void) {
        for (const [n, v] of this.form.fields) fn(v, n);
      }
    }
    runInNewContext(EARLY_PRESS_SCRIPT, { window, document: { querySelectorAll: () => [] }, FormData: FakeFormData });
    const attrs = new Map<string, string>([["data-action-form", "Stop everything|"]]);
    const form = {
      tagName: "FORM",
      method: "post",
      fields: [["reason", "Wrong prices"]] as [string, string][],
      hasAttribute: (n: string) => attrs.has(n),
      getAttribute: (n: string) => attrs.get(n) ?? null,
      setAttribute: (n: string, v: string) => attrs.set(n, v),
      removeAttribute: (n: string) => attrs.delete(n),
      querySelectorAll: () => [{ name: "org", value: "1" }],
    };
    const press = (defaultPrevented = false) => {
      const event = { target: form, defaultPrevented, prevented: false, preventDefault() { this.prevented = true; } };
      for (const fn of listeners.submit ?? []) fn(event);
      return event.prevented;
    };
    return { replaced, sent, press, attrs };
  }

  it("turns the page the server answered a POST with into a plain page view, so Refresh does not send it again", () => {
    expect(load(null).replaced).toHaveLength(1);
    // A page the app's router already keeps its own state for is left alone.
    expect(load({ __NA: true }).replaced).toHaveLength(0);
  });

  it("sends the first press, not the ones after it, and hands the typed fields to /form-resume", () => {
    const page = load();
    expect(page.press()).toBe(false);
    expect(page.attrs.get("aria-busy")).toBe("true");
    expect(page.press()).toBe(true);
    expect(page.press()).toBe(true);
    expect(page.sent).toHaveLength(1);
    expect(JSON.parse(page.sent[0]!).early).toMatchObject({ path: "/o/1/stop", mark: "Stop everything|", values: [["reason", "Wrong prices"]], hidden: [["org", "1"]] });
  });

  it("leaves presses the page's own script handled alone", () => {
    const page = load();
    expect(page.press(true)).toBe(false);
    expect(page.press(true)).toBe(false);
    expect(page.sent).toHaveLength(0);
  });
});
