import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

/**
 * `?account=` names the signed-in account to act as (lib/account-links.ts ACCOUNT_PARAM): the
 * sign-in proxy (lib/acting-proxy.ts) takes it off every page link and redirects. A page that used
 * the same name for something else (round 3, r3-01: the Ads account filter) lost it silently.
 * Only the sign-in slot links may build it; anything else needs its own name (e.g. `ad_account`).
 */
const web = fileURLToPath(new URL("..", import.meta.url));

/** Files that build `?account=<slot>` links for the sign-in slot itself. */
const SLOT_LINKS = new Set([
  // Sign out one account: /auth/logout?account=<slot>.
  "app/o/page.tsx",
  "components/app-shell.tsx",
  "app/auth/logout/route.ts",
]);

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (name === "node_modules" || name.startsWith(".")) return [];
    if (statSync(path).isDirectory()) return files(path);
    return /\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

describe("the ?account= query parameter", () => {
  it("is built only by the sign-in slot links", () => {
    const offenders = ["app", "components", "lib"]
      .flatMap((d) => files(join(web, d)))
      .map((path) => relative(web, path))
      .filter((rel) => !SLOT_LINKS.has(rel))
      .filter((rel) => /[?&]account=/.test(readFileSync(join(web, rel), "utf8")));
    // lib/accounts.ts and lib/acting-proxy.ts only describe the slot links in comments.
    expect(offenders.filter((rel) => rel !== "lib/accounts.ts" && rel !== "lib/acting-proxy.ts")).toEqual([]);
  });

  it("is not read as a page's own search parameter", () => {
    const offenders = files(join(web, "app"))
      .map((path) => relative(web, path))
      .filter((rel) => /\{[^}]*\baccount\b[^}]*\}\s*=\s*await searchParams/.test(readFileSync(join(web, rel), "utf8")));
    expect(offenders).toEqual([]);
  });
});
