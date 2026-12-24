import { describe, expect, it } from "vitest";

import {
  ACTING_COOKIE,
  ACTING_ORGS,
  MAX_ACCOUNTS,
  REMEMBERED_ORGS,
  type Account,
  accountCookie,
  accountForOrg,
  actingKey,
  actingSlot,
  addedLanding,
  parseActing,
  parseSlot,
  withAccount,
  withActing,
  canAddAccount,
  isSignedOut,
  orgKey,
  orgOfPath,
  primaryAccount,
  samePerson,
  signInAgainPath,
  slotFor,
} from "@/lib/accounts";
import { SWITCH_SHOWN, shownSwitchTargets, switchTargets } from "@/components/app-shell";
import { LAST_BRANDS, LAST_BRAND_COOKIE, openingBrand, rememberBrand } from "@/lib/last-brand";
import { SESSION_COOKIE, seal } from "@/lib/session";

const now = Math.floor(Date.now() / 1000);
const ORG_A = "11111111-1111-4111-8111-111111111111";
const ORG_B = "22222222-2222-4222-8222-222222222222";

function account(
  slot: number,
  email: string,
  extra: Partial<Account> = {},
): Account {
  return {
    slot,
    email,
    subject: `sub:${email}`,
    accessToken: `token-${slot}`,
    expiresAt: now + 3600,
    signedOut: false,
    ...extra,
  };
}

describe("account cookies", () => {
  it("keeps the first account in the cookie sign-in always used", () => {
    expect(accountCookie(0)).toBe(SESSION_COOKIE);
    expect(accountCookie(4)).toBe(`${SESSION_COOKIE}_4`);
    expect(() => accountCookie(MAX_ACCOUNTS)).toThrow();
    expect(() => accountCookie(-1)).toThrow();
  });

  it("allows five accounts at once", () => {
    expect(MAX_ACCOUNTS).toBe(5);
  });

  it("treats a token about to end as signed out", () => {
    expect(
      isSignedOut(
        { accessToken: "t", email: "a@x.in", expiresAt: now + 10 },
        now,
      ),
    ).toBe(true);
    expect(
      isSignedOut(
        { accessToken: "t", email: "a@x.in", expiresAt: now + 600 },
        now,
      ),
    ).toBe(false);
  });

  it("five accounts' cookies stay well inside header limits", async () => {
    // A provider access token of 1 kB (an RS256 JWT with the usual claims is about 0.9 kB),
    // the first account's ID token, and the most remembered businesses per account.
    const orgs = Array.from({ length: REMEMBERED_ORGS }, () => orgKey(ORG_A));
    let total = 0;
    for (let slot = 0; slot < MAX_ACCOUNTS; slot++) {
      const name = accountCookie(slot);
      const value = await seal(
        {
          accessToken: "x".repeat(1000),
          idToken: slot === 0 ? "y".repeat(1000) : undefined,
          expiresAt: now + 3600,
          email: "someone@example.com",
          subject: "user_01ABC",
          orgs,
        },
        "s".repeat(40),
        name,
        now + 3600,
      );
      expect(value.length).toBeLessThan(4000);
      total += name.length + value.length + 3;
    }
    // The account chosen per business and the brand used last per business, each full.
    let acting = "";
    for (let n = 0; n < ACTING_ORGS + 5; n++) acting = withActing(acting, String(n).padStart(8, "a"), n % MAX_ACCOUNTS);
    let brands = "";
    for (let n = 0; n < LAST_BRANDS + 5; n++) brands = rememberBrand(brands, String(n).padStart(8, "b"), ORG_A);
    expect(parseActing(acting).size).toBe(ACTING_ORGS);
    total += ACTING_COOKIE.length + acting.length + 3 + LAST_BRAND_COOKIE.length + encodeURIComponent(brands).length + 3;
    // Node's default limit for all request headers together is 16 kB; leave room for the rest.
    expect(total).toBeLessThan(12_000);
  });
});

describe("which account opens a page", () => {
  it("remembers a business by a short key", () => {
    expect(orgKey(ORG_A)).toBe("111111111111");
    expect(orgKey(ORG_A.toUpperCase())).toBe(orgKey(ORG_A));
  });

  it("reads the business from the address", () => {
    expect(orgOfPath(`/o/${ORG_A}/b/x/home`)).toBe(ORG_A);
    expect(orgOfPath(`/o/${ORG_A}`)).toBe(ORG_A);
    expect(orgOfPath(`/a/${ORG_A}/b/c`)).toBe(ORG_A);
    expect(orgOfPath("/o")).toBeNull();
    expect(orgOfPath("/o?notice=x")).toBeNull();
    expect(orgOfPath(`/invitations/${ORG_A}/i?token=t`)).toBeNull();
    expect(orgOfPath("/o/%E0%A4%A")).toBeNull();
    expect(orgOfPath(null)).toBeNull();
  });

  it("uses the account that remembers the business, so two tabs can show two accounts", () => {
    const a = account(0, "a@x.in", { orgs: [orgKey(ORG_A)] });
    const b = account(1, "b@x.in", { orgs: [orgKey(ORG_B)] });
    expect(accountForOrg([a, b], ORG_A)).toEqual({ account: a });
    expect(accountForOrg([a, b], ORG_B)).toEqual({ account: b });
  });

  it("asks the API when several accounts and none remembers the business", () => {
    const a = account(0, "a@x.in", { orgs: [] });
    const b = account(1, "b@x.in");
    expect(accountForOrg([a, b], ORG_A)).toEqual({ unknown: true });
  });

  it("leaves a single account to the API, as before", () => {
    const a = account(0, "a@x.in", { orgs: [orgKey(ORG_B)] });
    expect(accountForOrg([a], ORG_A)).toEqual({ account: a });
  });

  it("asks a signed-out account that owns the business to sign in again", () => {
    const a = account(0, "a@x.in", {
      orgs: [orgKey(ORG_A)],
      signedOut: true,
      expiresAt: now - 10,
    });
    const b = account(1, "b@x.in", { orgs: [orgKey(ORG_B)] });
    expect(accountForOrg([a, b], ORG_A)).toEqual({ signIn: a });
    expect(accountForOrg([a], ORG_B)).toEqual({ none: true });
    expect(signInAgainPath("/o/x", a)).toBe(
      "/auth/login?returnTo=%2Fo%2Fx&hint=a%40x.in",
    );
  });

  it("pages without a business use the first signed-in account", () => {
    const a = account(0, "a@x.in", { signedOut: true });
    const b = account(2, "b@x.in");
    const c = account(1, "c@x.in");
    expect(primaryAccount([a, b, c])).toBe(c);
    expect(primaryAccount([a])).toBeNull();
  });
});

describe("where a new sign-in goes", () => {
  it("replaces the same person's account", () => {
    const a = account(0, "a@x.in");
    const b = account(1, "b@x.in");
    expect(slotFor({ subject: "sub:b@x.in", email: "b@x.in" }, [a, b])).toEqual(
      { slot: 1 },
    );
    // Without a subject, the email decides, ignoring case.
    expect(samePerson({ email: "B@X.in" }, { email: "b@x.in" })).toBe(true);
    expect(samePerson({ email: "" }, { email: "" })).toBe(false);
    // Different subjects are different people, even with one email.
    expect(
      samePerson(
        { subject: "1", email: "a@x.in" },
        { subject: "2", email: "a@x.in" },
      ),
    ).toBe(false);
  });

  it("takes the first free slot", () => {
    expect(slotFor({ email: "n@x.in" }, [])).toEqual({ slot: 0 });
    expect(
      slotFor({ email: "n@x.in" }, [
        account(0, "a@x.in"),
        account(2, "c@x.in"),
      ]),
    ).toEqual({ slot: 1 });
  });

  it("refuses a sixth account, unless one has signed out", () => {
    const five = [0, 1, 2, 3, 4].map((slot) => account(slot, `${slot}@x.in`));
    expect(canAddAccount(five)).toBe(false);
    expect(slotFor({ email: "n@x.in" }, five)).toEqual({ full: true });
    const withStale = five.map((a) =>
      a.slot === 3
        ? { ...a, signedOut: true, expiresAt: now - 100 }
        : a.slot === 1
          ? { ...a, signedOut: true, expiresAt: now - 5 }
          : a,
    );
    expect(canAddAccount(withStale)).toBe(true);
    expect(slotFor({ email: "n@x.in" }, withStale)).toEqual({ slot: 3 });
  });
});

describe("account switcher", () => {
  it("lists every business once per signed-in account that is a member", () => {
    const targets = switchTargets(
      [
        {
          slot: 0,
          email: "a@x.in",
          signedOut: false,
          businesses: [
            { id: ORG_A, name: "A" },
            { id: ORG_B, name: "B" },
          ],
        },
        {
          slot: 1,
          email: "b@x.in",
          signedOut: false,
          businesses: [
            { id: ORG_B, name: "B" },
            { id: "c", name: "C" },
          ],
        },
        {
          slot: 2,
          email: "c@x.in",
          signedOut: true,
          businesses: [{ id: "d", name: "D" }],
        },
      ],
      ORG_A,
    );
    // B is shared by both accounts: listed under each, as each opens it with its own rights.
    expect(targets.map((t) => [t.business.name, t.email, t.slot])).toEqual([
      ["B", "a@x.in", 0],
      ["B", "b@x.in", 1],
      ["C", "b@x.in", 1],
    ]);
  });

  it("shows a few businesses and counts the rest, so Sign out stays near", () => {
    const many = Array.from({ length: 30 }, (_, i) => i);
    expect(shownSwitchTargets(many)).toEqual({ shown: many.slice(0, SWITCH_SHOWN), more: 30 - SWITCH_SHOWN });
    expect(shownSwitchTargets(many.slice(0, SWITCH_SHOWN))).toEqual({ shown: many.slice(0, SWITCH_SHOWN), more: 0 });
    expect(shownSwitchTargets([])).toEqual({ shown: [], more: 0 });
  });

  it("leaves out only the business as the account acting on this page", () => {
    const accounts = [
      { slot: 0, email: "p@x.in", signedOut: false, businesses: [{ id: ORG_B, name: "B" }] },
      { slot: 1, email: "q@x.in", signedOut: false, businesses: [{ id: ORG_B, name: "B" }] },
    ];
    expect(switchTargets(accounts, ORG_B, 0).map((t) => [t.business.name, t.email])).toEqual([["B", "q@x.in"]]);
    expect(switchTargets(accounts, ORG_B, 1).map((t) => [t.business.name, t.email])).toEqual([["B", "p@x.in"]]);
  });
});

describe("a link naming the account (t4-01)", () => {
  const p = account(0, "p@x.in", { orgs: [orgKey(ORG_B)] });
  const q = account(1, "q@x.in", { orgs: [orgKey(ORG_B)] });

  it("opens a shared business as the account chosen for it", () => {
    expect(accountForOrg([p, q], ORG_B)).toEqual({ account: p });
    expect(accountForOrg([p, q], ORG_B, 1)).toEqual({ account: q });
    // A choice of an account no longer signed in falls back to what the cookies remember.
    expect(accountForOrg([p, { ...q, signedOut: true }], ORG_B, 1)).toEqual({ account: p });
    expect(accountForOrg([p], ORG_B, 3)).toEqual({ account: p });
  });

  it("adds the account to an address, keeping its query and anchor", () => {
    expect(withAccount(`/o/${ORG_B}`, 1)).toBe(`/o/${ORG_B}?account=1`);
    expect(withAccount(`/o/${ORG_B}/b/x/team?tab=roles#me`, 2)).toBe(`/o/${ORG_B}/b/x/team?tab=roles&account=2#me`);
    expect(withAccount(`/o/${ORG_B}?account=0`, 3)).toBe(`/o/${ORG_B}?account=3`);
  });

  it("reads only real slots from a link", () => {
    expect(parseSlot("1")).toBe(1);
    expect(parseSlot("5")).toBeNull();
    expect(parseSlot("-1")).toBeNull();
    expect(parseSlot("01")).toBeNull();
    expect(parseSlot(null)).toBeNull();
  });

  it("remembers the choice per business, newest first, with a bound", () => {
    let value = withActing("", ORG_A, 0);
    value = withActing(value, ORG_B, 1);
    expect(actingSlot(value, ORG_A)).toBe(0);
    expect(actingSlot(value, ORG_B)).toBe(1);
    value = withActing(value, ORG_A, 2);
    expect(value.split("_")[0]).toBe(`${actingKey(ORG_A)}.2`);
    expect(actingSlot(withActing(value, ORG_A, null), ORG_A)).toBeNull();
    // Whatever else the cookie holds is ignored.
    const a = actingKey(ORG_A);
    const b = actingKey(ORG_B);
    expect(parseActing(`junk_${a}.9_${b}.4_${b}.2`)).toEqual(new Map([[b, 4]]));
  });
});

describe("where an added account lands (t4-01, t3-05)", () => {
  it("goes back to an invitation it was added for", () => {
    const invitation = `/invitations/${ORG_A}/inv?token=t`;
    expect(addedLanding({ again: false, slot: 1, businesses: [], returnTo: invitation })).toBe(invitation);
    expect(addedLanding({ again: false, slot: 1, businesses: [ORG_B], returnTo: invitation })).toBe(invitation);
  });

  it("opens its first business as itself, even when another account shares it", () => {
    expect(addedLanding({ again: false, slot: 1, businesses: [ORG_B], returnTo: "/o" })).toBe(`/o/${ORG_B}?account=1`);
    expect(addedLanding({ again: false, slot: 1, businesses: [], returnTo: "/o" })).toBe("/o?notice=account_added");
  });

  it("stays on the business page it was added from when it is a member, acting as itself", () => {
    const page = `/o/${ORG_B}/b/x/team`;
    expect(addedLanding({ again: false, slot: 2, businesses: [ORG_A, ORG_B], returnTo: page })).toBe(`${page}?account=2`);
    // Not a member of that business: its own first business instead.
    expect(addedLanding({ again: false, slot: 2, businesses: [ORG_A], returnTo: page })).toBe(`/o/${ORG_A}?account=2`);
    expect(addedLanding({ again: false, slot: 2, businesses: [], returnTo: page })).toBe("/o?notice=account_added");
  });

  it("says so when the account was already here", () => {
    expect(addedLanding({ again: true, slot: 0, businesses: [ORG_A], returnTo: `/o/${ORG_A}/b/x/home` })).toBe(
      "/o?notice=same_account",
    );
  });
});

describe("the brand used last, per business (t4-05)", () => {
  const BRAND_1 = "aaaaaaaa-0000-4000-8000-000000000001";
  const BRAND_2 = "bbbbbbbb-0000-4000-8000-000000000002";
  const BRAND_3 = "cccccccc-0000-4000-8000-000000000003";
  const alpha = [
    { id: BRAND_1, status: "active" },
    { id: BRAND_2, status: "active" },
  ];
  const bravo = [{ id: BRAND_3, status: "active" }];

  it("tells apart ids made at the same time (UUIDv7 share their first digits)", () => {
    const org1 = "01a29f13-ef46-7226-9e0d-bf642a700551";
    const org2 = "01a29f13-efa1-7344-92ed-1443f80f770a";
    const value = rememberBrand(rememberBrand("", org1, "01a29f13-ef58-74ec-818a-16044d68b81a"), org2, BRAND_3);
    expect(openingBrand([{ id: "01a29f13-ef58-74ec-818a-16044d68b81a", status: "active" }, ...bravo], value, org1)?.id).toBe(
      "01a29f13-ef58-74ec-818a-16044d68b81a",
    );
    expect(actingSlot(withActing(withActing("", org1, 0), org2, 1), org1)).toBe(0);
  });

  it("keeps each business's brand after visiting another business", () => {
    let value = rememberBrand("", ORG_A, BRAND_2);
    value = rememberBrand(value, ORG_B, BRAND_3);
    expect(openingBrand(alpha, value, ORG_A)?.id).toBe(BRAND_2);
    expect(openingBrand(bravo, value, ORG_B)?.id).toBe(BRAND_3);
  });

  it("opens the first active brand where none was used, or the one used is archived", () => {
    expect(openingBrand(alpha, "", ORG_A)?.id).toBe(BRAND_1);
    const value = rememberBrand("", ORG_A, BRAND_2);
    expect(openingBrand([alpha[0]!, { id: BRAND_2, status: "archived" }], value, ORG_A)?.id).toBe(BRAND_1);
  });

  it("still reads the old cookie of one brand id", () => {
    expect(openingBrand(alpha, BRAND_2, ORG_A)?.id).toBe(BRAND_2);
  });
});
