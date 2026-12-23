import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { notFound, redirect } from "next/navigation";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { directoryView } from "@/lib/accounts";
import { NO_LONGER_MEMBER, problemState } from "@/lib/form";
import { unreadChecks, unreadLine } from "@/lib/home";
import { pauseState } from "@/lib/pauses";
import { notePollFailure, notePolling, POLL_MAX_MS, pollDelay, pollRetryAfter, retryDelay } from "@/lib/poll";
import {
  callAction,
  callFormAction,
  errorWords,
  isStaleBuildError,
  mayReload,
  NOT_REACHED,
  RELOAD_GUARD_MS,
  resilient,
  staleMessage,
  UPDATED_RELOAD_YOURSELF,
  UPDATED_RELOADING,
} from "@/lib/recovery";
import { soft } from "@/lib/soft-read";
import type { ResumeEntry } from "@/lib/form-resume";
import { KEPT_IDENTITY, KEPT_MAX_MS, keptFor } from "@/lib/use-resilient-action";

vi.mock("next/navigation", async (original) => ({
  ...(await original<typeof import("next/navigation")>()),
  usePathname: () => "/o/org-1/b/brand-1/home",
}));

const web = fileURLToPath(new URL("..", import.meta.url));
const read = (path: string) => readFileSync(`${web}/${path}`, "utf8");

/** A browser stand-in: `reload` is counted, `document.cookie` keeps what was set last. */
function fakeWindow(path = "/o/x/b/y/calendar") {
  const reload = vi.fn();
  let cookie = "";
  vi.stubGlobal("window", { location: { pathname: path, search: "", reload } });
  vi.stubGlobal("document", {
    get cookie() {
      return cookie;
    },
    set cookie(value: string) {
      cookie = value.split(";")[0] ?? "";
    },
  });
  return { reload };
}

function oldBuild(): Error {
  const error = new Error('Server Action "7f00" was not found on the server.');
  error.name = "UnrecognizedActionError";
  return error;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the businesses page never takes 'could not list' for 'none' (t1-7)", () => {
  const account = (businesses: unknown[] | null, signedOut = false) => ({ signedOut, businesses });
  it("asks to try again when the only listing could not be read", () => {
    expect(directoryView([account(null)])).toBe("unreadable");
  });
  it("welcomes a new person only when the listing really came back empty", () => {
    expect(directoryView([account([])])).toBe("first");
  });
  it("lists the businesses it could read", () => {
    expect(directoryView([account([{ id: "a" }])])).toBe("list");
    expect(directoryView([account(null), account([{ id: "a" }])])).toBe("list");
  });
  it("with several accounts and nothing readable, still never offers a first business", () => {
    expect(directoryView([account(null), account([])])).toBe("unreadable");
    expect(directoryView([account([]), account([])])).toBe("list");
  });
  it("ignores signed-out accounts (their list is null by design)", () => {
    expect(directoryView([account([]), account(null, true)])).toBe("list");
  });
  it("the page shows the try-again state, not the create form, for it", () => {
    const page = read("app/o/page.tsx");
    expect(page).toMatch(/view === "unreadable"/);
    expect(page).toMatch(/We could not load your businesses just now/);
  });
});

describe("a removed member's save says so (t3-6)", () => {
  it("turns the API's 404 for the organization into words about access", () => {
    const state = problemState({ status: 404, code: "not_found", title: "organization not found" });
    expect(state.error).toBe(NO_LONGER_MEMBER);
    expect(state.error).toMatch(/no longer have access to this business/);
  });
  it("leaves other not-found answers as they were", () => {
    expect(problemState({ status: 404, code: "not_found", title: "brand not found" }).error).toBe("Brand not found.");
  });
});

describe("a read that fails takes down only its own part (t1-6)", () => {
  it("soft() gives null for a failed read", async () => {
    await expect(soft(Promise.reject(new Error("503")))).resolves.toBeNull();
    await expect(soft(Promise.resolve(0))).resolves.toBe(0);
  });
  it("soft() lets the sign-in redirect and not-found through", async () => {
    await expect(soft(Promise.resolve().then(() => redirect("/auth/login")))).rejects.toThrow();
    await expect(soft(Promise.resolve().then(() => notFound()))).rejects.toThrow();
  });
  it("the pause status says it couldn't be loaded, never 'AI is on'", () => {
    expect(pauseState(null, "b")).toEqual({ tone: "warning", key: "pause.unknown", n: 0 });
    expect(read("lib/i18n/en.ts")).toMatch(/"pause.unknown": "Pause status couldn't be loaded"/);
    expect(read("lib/i18n/hi.ts")).toMatch(/"pause.unknown":/);
  });
  it("names the Home checks that could not be read", () => {
    const names = unreadChecks({ "your posts": [], "ad spend": null, "your budgets": null, comments: { total: 0 } });
    expect(names).toEqual(["ad spend", "your budgets"]);
    expect(unreadLine(names)).toBe(
      "We couldn't check ad spend and your budgets just now, so something there may need you. Reload the page in a moment.",
    );
    expect(unreadLine([])).toBeNull();
  });
  it("the brand layout and Home read their side parts softly", () => {
    const layout = read("app/o/[org]/b/[brand]/layout.tsx");
    expect(layout).toMatch(/soft\(\s*client\s*\.GET\("\/api\/v1\/orgs\/\{org_id\}\/governance\/pauses"/);
    expect(layout).toMatch(/soft\(\s*client\s*\.GET\("\/api\/v1\/orgs\/\{org_id\}\/deletion"/);
    const home = read("app/o/[org]/b/[brand]/home/page.tsx");
    for (const path of ["spend-checks", "comments/waiting", "budget-stops", "/kpis", "governance/pauses", "objective-weights"]) {
      expect(home).toMatch(new RegExp(`soft\\(\\s*client\\s*\\.GET\\("[^"]*${path.replace("/", "\\/")}"`));
    }
  });
});

describe("an app update while a page is open (t3-4, t3-5, t3-9)", () => {
  it("knows an old page's save and a missing code file", () => {
    expect(isStaleBuildError(oldBuild())).toBe(true);
    const chunk = new Error("Loading chunk 812 failed.");
    chunk.name = "ChunkLoadError";
    expect(isStaleBuildError(chunk)).toBe(true);
    expect(isStaleBuildError(new TypeError("Failed to fetch dynamically imported module: /_next/x.js"))).toBe(true);
    expect(isStaleBuildError(new Error("Network down"))).toBe(false);
    expect(isStaleBuildError("nope")).toBe(false);
  });
  it("reloads at most once in a short while for the same address", () => {
    const now = 1_000_000;
    expect(mayReload(null, "/a", now)).toBe(true);
    expect(mayReload({ path: "/a", at: now - 1000 }, "/a", now)).toBe(false);
    expect(mayReload({ path: "/b", at: now - 1000 }, "/a", now)).toBe(true);
    expect(mayReload({ path: "/a", at: now - RELOAD_GUARD_MS - 1 }, "/a", now)).toBe(true);
  });
  it("a calendar move on an old page reloads and says so, instead of the error screen", async () => {
    const { reload } = fakeWindow();
    const result = await callFormAction(() => Promise.reject(oldBuild()), "Drag the entry again.");
    expect(result).toEqual({ error: "Drag the entry again." });
    expect(reload).toHaveBeenCalledTimes(1);
    // Straight after that reload it does not reload again, and says to reload by hand.
    const again = await callFormAction(() => Promise.reject(oldBuild()), "Drag the entry again.");
    expect(again).toEqual({ error: UPDATED_RELOAD_YOURSELF });
    expect(reload).toHaveBeenCalledTimes(1);
  });
  it("a save that did not reach the server is a message, not a crash", async () => {
    fakeWindow();
    await expect(callFormAction(() => Promise.reject(new TypeError("Failed to fetch")))).resolves.toEqual({ error: NOT_REACHED });
    await expect(callFormAction(() => Promise.resolve({ ok: "Moved." }))).resolves.toEqual({ ok: "Moved." });
  });
  it("callAction passes other errors on and tells the caller about an update", async () => {
    const { reload } = fakeWindow();
    const said: string[] = [];
    await expect(callAction(() => Promise.reject(oldBuild()), (m) => said.push(m))).resolves.toBeUndefined();
    expect(said).toEqual([UPDATED_RELOADING]);
    expect(reload).toHaveBeenCalledTimes(1);
    await expect(callAction(() => Promise.reject(new Error("boom")))).rejects.toThrow("boom");
  });
  it("staleMessage can say it without reloading (where a reload would lose typing)", () => {
    const { reload } = fakeWindow();
    expect(staleMessage(oldBuild(), false)).toBe(UPDATED_RELOAD_YOURSELF);
    expect(staleMessage(new Error("other"))).toBeNull();
    expect(reload).not.toHaveBeenCalled();
  });
  it("resilient() turns the update error into the form's message", async () => {
    fakeWindow();
    const wrapped = resilient(async (_s: { error?: string }, _d: FormData) => Promise.reject(oldBuild()));
    await expect(wrapped({}, new FormData())).resolves.toEqual({ error: UPDATED_RELOADING });
  });
  it("puts back what was typed only on the same page and for a short while", () => {
    const entry: ResumeEntry = {
      reason: "update",
      path: "/sign-in",
      identity: KEPT_IDENTITY,
      fields: [["email", "a@b.c"]],
      at: 1000,
    };
    expect(keptFor(entry, "/sign-in", 2000)?.fields).toEqual({ email: "a@b.c" });
    expect(keptFor(entry, "/o", 2000)).toBeNull();
    expect(keptFor(entry, "/sign-in", 1000 + KEPT_MAX_MS + 1)).toBeNull();
    expect(keptFor({ ...entry, identity: "another form" }, "/sign-in", 2000)).toBeNull();
    expect(keptFor(null, "/sign-in", 2000)).toBeNull();
  });
  it("keeps typing with the web server, never in the browser's storage", () => {
    for (const file of ["lib/use-resilient-action.ts", "lib/recovery.ts"]) {
      expect(read(file)).not.toMatch(/sessionStorage|localStorage/);
    }
  });
  it("every sign-in screen and the calendar use the shared handling", () => {
    for (const file of [
      "components/own-sign-in.tsx",
      "components/sign-in.tsx",
      "app/sign-in/reset/reset-form.tsx",
      "app/auth/dev/dev-form.tsx",
      "app/o/create-org-form.tsx",
      "components/weight-allocator.tsx",
    ]) {
      expect(read(file), file).toMatch(/useResilientAction/);
    }
    expect(read("app/auth/dev/page.tsx")).toMatch(/<DevSignInForm/);
    expect(read("app/o/[org]/b/[brand]/calendar/chip.tsx")).toMatch(/callFormAction\(/);
  });
});

describe("polling waits for the last round and backs off (t1-10)", () => {
  it("keeps the page's pace, slower when the server was slow, at most a minute", () => {
    expect(pollDelay(3)).toBe(3000);
    expect(pollDelay(3, 1000)).toBe(3000);
    expect(pollDelay(3, 8000)).toBe(16000);
    expect(pollDelay(3, 600_000)).toBe(POLL_MAX_MS);
  });
  it("after failures waits 1, 2, 4… times longer", () => {
    expect([1, 2, 3, 4].map((n) => retryDelay(5, n))).toEqual([5000, 10000, 20000, 40000]);
    expect(retryDelay(5, 10)).toBe(POLL_MAX_MS);
  });
  it("the error screen of a polling page keeps trying, slower each time; other pages do not", () => {
    notePolling("/p", 4, 0);
    expect(pollRetryAfter("/other", 10)).toBeNull();
    expect(pollRetryAfter("/p", 10)).toBe(4000);
    notePollFailure("/p", 10);
    expect(pollRetryAfter("/p", 20)).toBe(8000);
    notePollFailure("/p", 20);
    expect(pollRetryAfter("/p", 30)).toBe(16000);
    // A round that renders again starts from the page's pace.
    notePolling("/p", 4, 40);
    expect(pollRetryAfter("/p", 50)).toBe(4000);
    // Long after the last round, an error there is not the poll's.
    expect(pollRetryAfter("/p", 40 + POLL_MAX_MS * 2 + 1)).toBeNull();
  });
  it("PollRefresh chains rounds instead of a fixed interval", () => {
    const source = read("components/poll-refresh.tsx");
    expect(source).not.toMatch(/setInterval/);
    expect(source).toMatch(/document\.hidden/);
    expect(source).toMatch(/useTransition/);
  });
});

describe("the error screen (t1-5, t1-11, t3-5)", () => {
  it("explains the reference in words", () => {
    expect(errorWords({ digest: "3155770441" }).reference).toBe(
      "If it keeps happening, tell support this reference so they can find what went wrong: 3155770441",
    );
    expect(errorWords({}).reference).toBeNull();
  });
  it("offers Try again (a real retry), Home and Your businesses", async () => {
    const { ErrorScreen } = await import("@/components/error-screen");
    const error = Object.assign(new Error("x"), { digest: "42" });
    const html = renderToStaticMarkup(<ErrorScreen error={error} retry={() => undefined} home="/o/a/b/c/home" />);
    expect(html).toContain("Try again");
    expect(html).toContain('href="/o/a/b/c/home"');
    expect(html).toContain('href="/o"');
    expect(html).toContain("tell support this reference");
    expect(html).not.toContain("Reference: 42");
  });
  it("uses Next's retry (refresh + reset), and the brand pages have their own boundary", () => {
    expect(read("app/error.tsx")).toMatch(/retry=\{retry\}/);
    expect(read("app/error.tsx")).not.toMatch(/onClick=\{reset\}/);
    const brand = read("app/o/[org]/b/[brand]/error.tsx");
    expect(brand).toMatch(/home=\{`\/o\/\$\{org\}\/b\/\$\{brand\}\/home`\}/);
  });
});
