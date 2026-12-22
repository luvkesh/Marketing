/**
 * Links that name the signed-in account to act as (lib/accounts.ts `ACTING_COOKIE`). Kept
 * apart, without imports, so the account menu (a client component) can build them.
 */

/** The query parameter a link names its account with. */
export const ACCOUNT_PARAM = "account";

/** `path` opened as the account in `slot` (the proxy remembers the choice for its business). */
export function withAccount(path: string, slot: number): string {
  const hash = path.indexOf("#");
  const body = hash >= 0 ? path.slice(0, hash) : path;
  const tail = hash >= 0 ? path.slice(hash) : "";
  const mark = body.indexOf("?");
  const pathname = mark >= 0 ? body.slice(0, mark) : body;
  const query = new URLSearchParams(mark >= 0 ? body.slice(mark + 1) : "");
  query.set(ACCOUNT_PARAM, String(slot));
  return `${pathname}?${query.toString()}${tail}`;
}
