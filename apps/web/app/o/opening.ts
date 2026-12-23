import { lastBusiness } from "@/lib/last-brand";

interface Live {
  slot: number;
  businesses: { id: string; suspended: boolean }[] | null;
}

/**
 * The business a returning visit opens: the one used last (from the brand cookie), else the
 * only one; none when there are several and none is remembered, or there are none yet.
 */
export function openingBusiness(live: readonly Live[], cookie: string | undefined): string | undefined {
  const open = live.flatMap((a) => (a.businesses ?? []).filter((b) => !b.suspended).map((b) => b.id));
  const ids = [...new Set(open)];
  const last = lastBusiness(cookie, ids);
  if (last) return last;
  return ids.length === 1 ? ids[0] : undefined;
}

/**
 * Who owns a new business by default: the account named in `owner` (the one whose business
 * the person was in, from the account menu); right after adding an account, the first one
 * with no business yet; else the first signed-in one.
 */
export function ownerSlot(live: readonly Live[], owner: string | undefined, notice: string | undefined): number | undefined {
  const named = owner !== undefined && /^\d$/.test(owner) ? live.find((a) => a.slot === Number(owner)) : undefined;
  if (named) return named.slot;
  if (notice === "account_added") {
    const empty = live.find((a) => a.businesses?.length === 0);
    if (empty) return empty.slot;
  }
  return live[0]?.slot;
}
