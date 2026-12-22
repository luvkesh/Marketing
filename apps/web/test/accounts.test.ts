import { describe, expect, it } from "vitest";

import {
  MAX_ACCOUNTS,
  REMEMBERED_ORGS,
  type Account,
  accountCookie,
  accountForOrg,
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
  it("lists every other business of every signed-in account once", () => {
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
    expect(targets.map((t) => [t.business.name, t.email])).toEqual([
      ["B", "a@x.in"],
      ["C", "b@x.in"],
    ]);
  });

  it("shows a few businesses and counts the rest, so Sign out stays near", () => {
    const many = Array.from({ length: 30 }, (_, i) => i);
    expect(shownSwitchTargets(many)).toEqual({ shown: many.slice(0, SWITCH_SHOWN), more: 30 - SWITCH_SHOWN });
    expect(shownSwitchTargets(many.slice(0, SWITCH_SHOWN))).toEqual({ shown: many.slice(0, SWITCH_SHOWN), more: 0 });
    expect(shownSwitchTargets([])).toEqual({ shown: [], more: 0 });
  });
});
