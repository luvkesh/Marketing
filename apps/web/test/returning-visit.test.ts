import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { openingBusiness, ownerSlot } from "@/app/o/opening";
import {
  REMEMBERED_BRANDS,
  lastBusiness,
  openingBrand,
  parseLastBrands,
  rememberBrand,
  rememberedBrand,
  samePage,
} from "@/lib/last-brand";
import { cleanCode } from "@/lib/sign-in-code";

const ORG_A = "01a29413-5368-7a9c-bde5-5394988675a0";
const ORG_B = "01a29ecc-c92d-7b11-8a3e-000000000001";
const BRAND_A1 = "01a29ecc-0000-7000-8000-00000000a001";
const BRAND_A2 = "01a29ed0-7235-7000-8000-00000000a002";
const BRAND_B1 = "01a29ed0-0000-7000-8000-00000000b001";

describe("the last brand, per business", () => {
  it("keeps one brand for each business, the latest first", () => {
    let cookie = rememberBrand("", ORG_A, BRAND_A2);
    cookie = rememberBrand(cookie, ORG_B, BRAND_B1);
    // Working in business B does not forget business A's brand (t5: it used to).
    expect(rememberedBrand(cookie, ORG_A)).toBe(BRAND_A2);
    expect(rememberedBrand(cookie, ORG_B)).toBe(BRAND_B1);
    cookie = rememberBrand(cookie, ORG_A, BRAND_A1);
    expect(rememberedBrand(cookie, ORG_A)).toBe(BRAND_A1);
    expect(parseLastBrands(cookie)).toHaveLength(2);
    expect(lastBusiness(cookie, [ORG_B, ORG_A])).toBe(ORG_A);
  });

  it("stays small and reads an older cookie's bare brand id", () => {
    let cookie = "";
    for (let i = 0; i < 30; i++) cookie = rememberBrand(cookie, `${String(i).padStart(8, "0")}-0000-7000-8000-000000000000`, BRAND_A1);
    expect(parseLastBrands(cookie)).toHaveLength(REMEMBERED_BRANDS);
    expect(cookie.length).toBeLessThan(600);
    expect(rememberedBrand(BRAND_A2, ORG_A)).toBe(BRAND_A2);
    expect(lastBusiness(BRAND_A2, [ORG_A])).toBeUndefined();
    expect(parseLastBrands("x:y:z,%E0%A4%A,<script>")).toEqual([]);
  });

  it("opens the remembered brand only while it is active", () => {
    const brands = [
      { id: BRAND_A1, status: "active" },
      { id: BRAND_A2, status: "archived" },
    ];
    expect(openingBrand(brands, BRAND_A2)?.id).toBe(BRAND_A1);
    expect(openingBrand([...brands, { id: "c", status: "active" }], "c")?.id).toBe("c");
  });

  it("keeps a plain page name when switching, else Home", () => {
    expect(samePage("competitors")).toBe("competitors");
    expect(samePage("tracked-links")).toBe("tracked-links");
    expect(samePage(undefined)).toBe("home");
    expect(samePage("01a29413")).toBe("home");
    expect(samePage("../admin")).toBe("home");
    expect(samePage("Competitors?x=1")).toBe("home");
  });
});

describe("a returning visit", () => {
  const live = [
    { slot: 0, businesses: [{ id: ORG_A, suspended: false }] },
    { slot: 1, businesses: [] },
  ];

  it("opens the only business, or the one used last", () => {
    expect(openingBusiness(live, undefined)).toBe(ORG_A);
    const two = [{ slot: 0, businesses: [{ id: ORG_A, suspended: false }, { id: ORG_B, suspended: false }] }];
    expect(openingBusiness(two, undefined)).toBeUndefined();
    expect(openingBusiness(two, rememberBrand("", ORG_B, BRAND_B1))).toBe(ORG_B);
  });

  it("never opens a suspended business, and lists when there is none", () => {
    expect(openingBusiness([{ slot: 0, businesses: [{ id: ORG_A, suspended: true }] }], undefined)).toBeUndefined();
    expect(openingBusiness([{ slot: 0, businesses: null }], rememberBrand("", ORG_A, BRAND_A1))).toBeUndefined();
  });
});

describe("who owns a new business by default", () => {
  const live = [
    { slot: 0, businesses: [{ id: ORG_A, suspended: false }] },
    { slot: 2, businesses: [{ id: ORG_B, suspended: false }] },
    { slot: 3, businesses: [] },
  ];

  it("is the account the person was working in", () => {
    expect(ownerSlot(live, "2", undefined)).toBe(2);
    // Not the first account without a business (t5).
    expect(ownerSlot(live, undefined, undefined)).toBe(0);
  });

  it("is the account just added, right after adding it", () => {
    expect(ownerSlot(live, undefined, "account_added")).toBe(3);
  });

  it("ignores an owner that is not signed in here", () => {
    expect(ownerSlot(live, "4", undefined)).toBe(0);
    expect(ownerSlot(live, "x", undefined)).toBe(0);
  });
});

describe("a typed code", () => {
  it("drops spaces and dashes from a pasted code", () => {
    expect(cleanCode("123 456")).toBe("123456");
    expect(cleanCode(" 123-456 ")).toBe("123456");
    expect(cleanCode("1234567")).toBe("123456");
  });
});

describe("one business mark everywhere", () => {
  const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");

  it("the list, the menu and the sidebar all draw it with BusinessMark", () => {
    expect(read("../app/o/page.tsx")).toContain("<BusinessMark");
    expect(read("../app/o/page.tsx")).not.toContain("initial(m.name)");
    expect(read("../components/app-shell.tsx")).toContain("<BusinessMark id={orgId}");
    // A whole emoji, not half of one (t1).
    expect(read("../components/business-mark.tsx")).toContain("initial(name)");
    expect(read("../../../packages/ui/src/css/app.css")).toContain(".mos-business-mark-md");
  });
});

describe("signing out of one account", () => {
  it("keeps it listed as signed out, with no token left", async () => {
    const { signedOutCopy } = await import("@/lib/auth");
    const { isSignedOut } = await import("@/lib/accounts");
    const kept = signedOutCopy({
      accessToken: "secret",
      refreshToken: "refresh",
      idToken: "id",
      workosSessionId: "session_1",
      expiresAt: Date.now() / 1000 + 3600,
      email: "a@example.test",
      subject: "user_1",
      orgs: ["01a29413536"],
    });
    expect(kept).toEqual({ accessToken: "", expiresAt: 0, email: "a@example.test", subject: "user_1", orgs: ["01a29413536"] });
    expect(isSignedOut(kept)).toBe(true);
  });
});
