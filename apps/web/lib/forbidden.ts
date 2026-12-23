/**
 * A page the person's role does not open. The API answers 403 `forbidden` with the right it
 * needs ("requires 'members.read'"); `data()` marks the error with a digest naming that right,
 * which Next.js passes to the error boundary even in production (where messages are hidden),
 * so the page says which right is missing instead of "Something went wrong".
 */
const PREFIX = "mos-forbidden";

/** The digest for a refusal whose detail names the right (or none). Unique per error. */
export function forbiddenDigest(detail: unknown): string {
  const right = typeof detail === "string" ? (/'([a-z_]+\.[a-z_]+)'/.exec(detail)?.[1] ?? "") : "";
  return `${PREFIX}:${right}:${Math.random().toString(36).slice(2, 10)}`;
}

/** The right a page needed (`""` when unknown), or null when the error is not a refusal. */
export function forbiddenRight(digest: string | undefined): string | null {
  if (!digest?.startsWith(`${PREFIX}:`)) return null;
  return digest.split(":")[1] ?? "";
}
