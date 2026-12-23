import "server-only";

import type { ApiClient } from "@mos/api-client";

import { decidableBy, decidesAnything, ownRequest } from "./approvals";
import { waitingCounts } from "./home";
import type { Rights } from "./roles";
import { STUDIO_WAITING_LIMIT, studioWaiting } from "./studio-review";

/** Requests read for the count; more reads "99+". */
export const WAITING_LIMIT = 100;

/**
 * What waits for this person on a brand, read the one way the top bar and Home both count it:
 * requests they may decide (lib/approvals `decidableBy`), statements they may approve and
 * Studio drafts waiting for their review. Someone who may decide none of these gets no number
 * (`waitingBadge`); only Home asks (`informOthers`) for the requests that wait for an approver,
 * to show them as "Waiting for approval", not as waiting for this person. A list that cannot
 * be read is null, so the count is not shown as zero. `others` counts this person's own
 * requests that wait for someone else (they may still withdraw them).
 */
export async function readWaiting(
  client: ApiClient,
  org: string,
  brand: string,
  me: { id: string },
  rights: Rights,
  { informOthers = false }: { informOthers?: boolean } = {},
) {
  const base = `/o/${org}/b/${brand}`;
  const path = { org_id: org, brand_id: brand };
  const readPending = () =>
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals", {
        params: { path, query: { status: "pending", limit: WAITING_LIMIT } },
      })
      .then((r) => r.data ?? null)
      .catch(() => null);
  if (!decidesAnything(rights)) {
    const pending = informOthers ? await readPending() : [];
    return {
      decides: false,
      approvals: pending,
      full: (pending?.length ?? 0) >= WAITING_LIMIT,
      others: 0,
      drafts: [],
      counts: waitingCounts(pending, [], []),
    };
  }
  const studio = <S extends "in_review" | "in_qa">(status: S) => ({ params: { path, query: { status, limit: STUDIO_WAITING_LIMIT } } });
  const [pending, claims, briefs, masters, adaptations] = await Promise.all([
    readPending(),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", { params: { path } })
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", studio("in_review"))
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content", studio("in_qa"))
      .then((r) => r.data ?? null)
      .catch(() => null),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", studio("in_qa"))
      .then((r) => r.data ?? null)
      .catch(() => null),
  ]);
  const approvals = pending ? decidableBy(pending, me.id, rights) : null;
  const drafts = studioWaiting({ briefs, masters, adaptations }, me.id, rights, base);
  return {
    decides: true,
    approvals,
    // The API gave its most: there may be more than counted.
    full: (pending?.length ?? 0) >= WAITING_LIMIT,
    others: pending && approvals ? pending.filter((a) => ownRequest(a.action_request, me.id) && !approvals.includes(a)).length : 0,
    drafts,
    counts: waitingCounts(approvals, claims, drafts),
  };
}

/** The top bar's number: null (no badge) when nothing could be read or nothing is for this person. */
export function waitingBadge(w: Awaited<ReturnType<typeof readWaiting>>): number | null {
  if (!w.decides) return null;
  if (w.counts.approvals === null && w.counts.statements === null && w.counts.drafts === null) return null;
  return w.full ? WAITING_LIMIT + w.counts.total : w.counts.total;
}
