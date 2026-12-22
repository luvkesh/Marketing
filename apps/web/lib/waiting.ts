import "server-only";

import type { ApiClient } from "@mos/api-client";

import { decidableBy, decidesAnything } from "./approvals";
import { waitingCounts } from "./home";
import type { Rights } from "./roles";
import { STUDIO_WAITING_LIMIT, studioWaiting } from "./studio-review";

/** Requests read for the count; more reads "99+". */
export const WAITING_LIMIT = 100;

/**
 * What waits for this person on a brand, read the one way the top bar and Home both count it:
 * requests they may decide (lib/approvals `decidableBy`), statements they may approve and
 * Studio drafts waiting for their review. Someone who may decide none of these gets nothing
 * read and no number. A list that cannot be read is null, so the count is not shown as zero.
 */
export async function readWaiting(
  client: ApiClient,
  org: string,
  brand: string,
  me: { id: string },
  rights: Rights,
) {
  const base = `/o/${org}/b/${brand}`;
  const path = { org_id: org, brand_id: brand };
  if (!decidesAnything(rights)) {
    return { decides: false, approvals: [], full: false, drafts: [], counts: waitingCounts([], [], []) };
  }
  const studio = <S extends "in_review" | "in_qa">(status: S) => ({ params: { path, query: { status, limit: STUDIO_WAITING_LIMIT } } });
  const [pending, claims, briefs, masters, adaptations] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals", {
        params: { path, query: { status: "pending", limit: WAITING_LIMIT } },
      })
      .then((r) => r.data ?? null)
      .catch(() => null),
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
