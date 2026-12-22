import {
  ACCOUNT_PARAM,
  ACCOUNT_SLOTS,
  ACTING_COOKIE,
  accountCookie,
  actingSlot,
  isSignedOut,
  orgOfPath,
  parseSlot,
  remembers,
  withActing,
} from "./accounts";
import { type Session, unseal } from "./session";

/**
 * Which signed-in account acts in a business, decided in the proxy where cookies can be set
 * on any request (pages and server components cannot). No "server-only": the proxy runs it.
 *
 * - A link that names an account (`/o/<org>…?account=<slot>`, lib/accounts.ts `withAccount`)
 *   is remembered for that business and the address is cleaned of it.
 * - A business no cookie knows, with several accounts signed in, is looked up once with the
 *   API (`GET /me` for each account) and the member is remembered, so later requests do not
 *   ask again (before, every page, logo and palette request asked once per account).
 */

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type ActingDecision =
  /** Remember `slot` for the business and send the browser to `location` (the query cleaned). */
  | { kind: "chosen"; value: string; location: string }
  /** Remember `slot` for the business, for this request too. */
  | { kind: "found"; value: string }
  | { kind: "none" };

interface CookieReader {
  get(name: string): { value: string } | undefined;
}

export async function actingDecision(
  method: string,
  url: URL,
  cookies: CookieReader,
  env: Record<string, string | undefined> = process.env,
  fetcher: typeof fetch = fetch,
): Promise<ActingDecision> {
  if (method !== "GET" && method !== "HEAD") return { kind: "none" };
  const org = orgOfPath(url.pathname);
  if (!org || !UUID.test(org)) return { kind: "none" };
  const current = cookies.get(ACTING_COOKIE)?.value;
  const named = url.searchParams.has(ACCOUNT_PARAM);
  if (named) {
    const slot = parseSlot(url.searchParams.get(ACCOUNT_PARAM));
    const clean = new URL(url.toString());
    clean.searchParams.delete(ACCOUNT_PARAM);
    const location = clean.pathname + clean.search + clean.hash;
    if (slot === null) return { kind: "chosen", value: current ?? "", location };
    return { kind: "chosen", value: withActing(current, org, slot), location };
  }
  if (actingSlot(current, org) !== null) return { kind: "none" };
  const secret = env.MOS_SESSION_SECRET ?? "";
  const apiUrl = (env.MOS_API_URL ?? "").replace(/\/$/, "");
  if (!secret || !apiUrl) return { kind: "none" };
  const accounts = (
    await Promise.all(
      ACCOUNT_SLOTS.map(async (slot) => {
        const name = accountCookie(slot);
        const session = await unseal<Session>(cookies.get(name)?.value, secret, name);
        return session && !isSignedOut(session) ? { slot, session } : null;
      }),
    )
  ).filter((a): a is { slot: number; session: Session } => a !== null);
  // One account, or one that remembers the business: nothing to ask (lib/accounts.ts).
  if (accounts.length < 2 || accounts.some((a) => remembers(a.session, org))) return { kind: "none" };
  const answers = await Promise.all(
    accounts.map(async ({ session }) => {
      try {
        const response = await fetcher(`${apiUrl}/api/v1/me`, {
          headers: { Authorization: `Bearer ${session.accessToken}` },
          cache: "no-store",
          signal: AbortSignal.timeout(5_000),
        });
        if (!response.ok) return false;
        const body = (await response.json()) as { memberships?: { organization_id?: string }[] };
        return (body.memberships ?? []).some((m) => m.organization_id === org);
      } catch {
        return false;
      }
    }),
  );
  const member = accounts.find((_, i) => answers[i]);
  return member ? { kind: "found", value: withActing(current, org, member.slot) } : { kind: "none" };
}
