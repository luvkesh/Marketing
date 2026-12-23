import { describe, expect, it } from "vitest";

import { ACTING_COOKIE, accountCookie, actingSlot, orgKey, withActing } from "@/lib/accounts";
import { actingDecision } from "@/lib/acting-proxy";
import { seal, type Session } from "@/lib/session";

const SECRET = "s".repeat(40);
const ORG = "22222222-2222-4222-8222-222222222222";
const env = { MOS_SESSION_SECRET: SECRET, MOS_API_URL: "http://api.test" };
const now = Math.floor(Date.now() / 1000);

async function jar(sessions: (Partial<Session> & { email: string })[], extra: Record<string, string> = {}) {
  const values: Record<string, string> = { ...extra };
  for (const [slot, s] of sessions.entries()) {
    const name = accountCookie(slot);
    values[name] = await seal(
      { accessToken: `token-${slot}`, expiresAt: now + 3600, ...s },
      SECRET,
      name,
      now + 3600,
    );
  }
  return { get: (name: string) => (name in values ? { value: values[name] as string } : undefined) };
}

/** A stand-in API: `members` lists which tokens belong to ORG; counts the calls. */
function api(members: string[]) {
  const calls: string[] = [];
  const fetcher = (async (_url: string, init?: RequestInit) => {
    const token = String((init?.headers as Record<string, string>).Authorization).replace("Bearer ", "");
    calls.push(token);
    return new Response(
      JSON.stringify({ memberships: members.includes(token) ? [{ organization_id: ORG }] : [] }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  }) as typeof fetch;
  return { fetcher, calls };
}

describe("the proxy's choice of account per business", () => {
  it("remembers the account a link names and cleans the address (t4-01)", async () => {
    const cookies = await jar([{ email: "p@x.in" }, { email: "q@x.in" }]);
    const url = new URL(`http://web.test/o/${ORG}/b/x/team?tab=a&account=1`);
    const decision = await actingDecision("GET", url, cookies, env, api([]).fetcher);
    expect(decision.kind).toBe("chosen");
    if (decision.kind !== "chosen") return;
    expect(decision.location).toBe(`/o/${ORG}/b/x/team?tab=a`);
    expect(actingSlot(decision.value, ORG)).toBe(1);
  });

  it("ignores a slot that is not one, and anything but GET", async () => {
    const cookies = await jar([{ email: "p@x.in" }]);
    const bad = await actingDecision("GET", new URL(`http://web.test/o/${ORG}?account=9`), cookies, env, api([]).fetcher);
    expect(bad).toEqual({ kind: "chosen", value: "", location: `/o/${ORG}` });
    const post = await actingDecision("POST", new URL(`http://web.test/o/${ORG}?account=1`), cookies, env, api([]).fetcher);
    expect(post).toEqual({ kind: "none" });
  });

  it("asks the API once for a business no cookie knows, and remembers the member (t4-07)", async () => {
    const cookies = await jar([{ email: "p@x.in" }, { email: "q@x.in" }, { email: "r@x.in" }]);
    const { fetcher, calls } = api(["token-2"]);
    const decision = await actingDecision("GET", new URL(`http://web.test/o/${ORG}/b/x/home`), cookies, env, fetcher);
    expect(calls).toHaveLength(3);
    expect(decision.kind).toBe("found");
    if (decision.kind === "found") expect(actingSlot(decision.value, ORG)).toBe(2);

    // Once remembered, nothing is asked.
    const known = await jar([{ email: "p@x.in" }, { email: "q@x.in" }, { email: "r@x.in" }], {
      [ACTING_COOKIE]: withActing("", ORG, 2),
    });
    const again = api(["token-2"]);
    expect(await actingDecision("GET", new URL(`http://web.test/o/${ORG}/b/x/home`), known, env, again.fetcher)).toEqual({
      kind: "none",
    });
    expect(again.calls).toHaveLength(0);
  });

  it("asks nothing with one account, or when an account's cookie remembers the business", async () => {
    const one = api(["token-0"]);
    await actingDecision("GET", new URL(`http://web.test/o/${ORG}`), await jar([{ email: "p@x.in" }]), env, one.fetcher);
    expect(one.calls).toHaveLength(0);
    const remembered = api(["token-1"]);
    const cookies = await jar([{ email: "p@x.in" }, { email: "q@x.in", orgs: [orgKey(ORG)] }]);
    await actingDecision("GET", new URL(`http://web.test/o/${ORG}`), cookies, env, remembered.fetcher);
    expect(remembered.calls).toHaveLength(0);
  });

  it("leaves addresses outside a business alone", async () => {
    const cookies = await jar([{ email: "p@x.in" }, { email: "q@x.in" }]);
    const { fetcher, calls } = api([]);
    expect(await actingDecision("GET", new URL("http://web.test/o?account=1"), cookies, env, fetcher)).toEqual({ kind: "none" });
    expect(await actingDecision("GET", new URL(`http://web.test/invitations/${ORG}/x`), cookies, env, fetcher)).toEqual({
      kind: "none",
    });
    expect(calls).toHaveLength(0);
  });
});
