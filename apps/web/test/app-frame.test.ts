import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { en } from "@/lib/i18n/en";
import { hi } from "@/lib/i18n/hi";
import { NAV } from "@/lib/nav";
import { notFoundLinks } from "@/lib/not-found";

const root = join(__dirname, "..");
const read = (path: string) => readFileSync(join(root, path), "utf8");
const brand = "app/o/[org]/b/[brand]";

describe("a missing page inside a brand keeps a way back", () => {
  it("leads to Home, and to the list a missing record belongs to", () => {
    expect(notFoundLinks("/o/1/b/2/ads/abc", NAV)).toEqual({
      home: "/o/1/b/2/home",
      section: { href: "/o/1/b/2/ads", label: "Ads" },
    });
    expect(notFoundLinks("/o/1/b/2/knowledge/xyz/more", NAV)?.section?.href).toBe("/o/1/b/2/knowledge");
  });

  it("offers only Home for a page that is not there or not open to the person", () => {
    expect(notFoundLinks("/o/1/b/2/nope", NAV)).toEqual({ home: "/o/1/b/2/home", section: null });
    expect(notFoundLinks("/o/1/b/2/contacts", NAV)?.section).toBeNull();
    expect(notFoundLinks("/o/1/b/2/home/x", NAV)?.section).toBeNull();
    expect(notFoundLinks("/o/1", NAV)).toBeNull();
  });

  it("has a not-found and an error page inside the brand's frame, each naming the tab", () => {
    for (const file of [`${brand}/not-found.tsx`, "app/not-found.tsx", "components/error-screen.tsx"]) {
      expect(read(file), file).toContain("<DocumentTitle");
    }
    // Both error pages draw the shared error screen, which names the tab and leads back.
    for (const file of [`${brand}/error.tsx`, "app/error.tsx"]) expect(read(file), file).toContain("<ErrorScreen");
    expect(read(`${brand}/error.tsx`)).toContain("home=");
    expect(read("components/error-screen.tsx")).toContain("Go to Home");
  });
});

describe("the app frame", () => {
  it("sends a signed-out person back to the page they asked for after signing in", () => {
    const layout = read(`${brand}/layout.tsx`);
    expect(layout).toContain("get(PATH_HEADER)");
    expect(layout).not.toContain("await api(`${base}/home`)");
  });

  it("lists the organization's brands at /o/<org>/brands", () => {
    const page = read("app/o/[org]/brands/page.tsx");
    expect(page).toContain("/brands/new");
    expect(page).toContain("/home");
  });

  it("sets Preferences apart from the theme choices in the account menu", () => {
    const shell = read("components/app-shell.tsx");
    const themes = shell.indexOf("THEMES.map");
    const prefs = shell.indexOf("`${base}/preferences`");
    expect(shell.slice(themes, prefs)).toContain("<DropdownMenuSeparator />");
  });

  it("draws one clear focus ring in the top bar and the menu", () => {
    expect(read("../../packages/ui/src/styles.css")).toMatch(
      /\.mos-bar :focus-visible:not\(input\):not\(textarea\) \{\s*outline: 2px solid var\(--mos-focus\)/,
    );
  });

  it("draws no ring around the search box inside the search panel (no box in a box)", () => {
    // The search box draws no outline of its own, and the bar's ring leaves text boxes out.
    expect(read("components/command-palette.tsx")).toContain('className="w-full bg-transparent text-sm outline-none"');
  });

  it("has every word of the search box, the account menu and the menu button in Hindi", () => {
    const keys = (Object.keys(en) as (keyof typeof en)[]).filter((k) => /^(palette|shell|notfound)\./.test(k));
    expect(keys.length).toBeGreaterThan(30);
    for (const key of keys) {
      if (key === "shell.ask" || key === "shell.preferences") continue;
      expect(hi[key], key).not.toBe(en[key]);
    }
    const shell = read("components/app-shell.tsx");
    for (const english of ["Narrow the menu", "Widen the menu", "Add another account", "All businesses and accounts", "Sign out of"]) {
      expect(shell, english).not.toContain(english);
    }
    const palette = read("components/command-palette.tsx");
    for (const english of ["Go to a page", "Search this brand", "Pages are listed", '"Page"']) {
      expect(palette, english).not.toContain(english);
    }
  });
});
