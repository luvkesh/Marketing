import "server-only";

import type { ApiClient } from "@mos/api-client";

import { decidableBy, decidesAnything, ownRequest } from "./approvals";
import { waitingCounts } from "./home";
import { can, type Rights } from "./roles";
import { changesInReview } from "./site-reviews";
import { reviewsWaiting } from "./sites";
import { handPostsWaiting, planningWaiting, STUDIO_WAITING_LIMIT, studioWaiting } from "./studio-review";

/** Requests read for the count; more reads "99+". */
export const WAITING_LIMIT = 100;

type Publications = Parameters<typeof handPostsWaiting>[0];

/**
 * What waits for this person on a brand, read from the lists Home shows. The top bar asks the
 * API for the same count in one request (`readWaitingBadge`, mos/api/waiting.py, which counts
 * by these same rules: keep the two in step):
 * requests they may decide (lib/approvals `decidableBy`), statements they may approve, Studio
 * drafts waiting for their review, strategies and month plans they may decide (the API's
 * `/waiting-decisions`), posts waiting for them to put up by hand, and website changes in
 * review they may approve. Someone with none of these gets no number (`waitingBadge`); only
 * Home asks (`informOthers`) for the requests that wait for an approver, to show them as
 * "Waiting for approval", not as waiting for this person. A list that cannot be read is null,
 * so the count is not shown as zero. `others` counts this person's own requests and website
 * changes that wait for someone else (they may still withdraw them). Home passes the
 * publications it already read, so they are not read twice.
 */
export async function readWaiting(
  client: ApiClient,
  org: string,
  brand: string,
  me: { id: string },
  rights: Rights,
  { informOthers = false, publications }: { informOthers?: boolean; publications?: Publications } = {},
) {
  const base = `/o/${org}/b/${brand}`;
  const path = { org_id: org, brand_id: brand };
  const approver = decidesAnything(rights);
  const readPending = () =>
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals", {
        params: { path, query: { status: "pending", limit: WAITING_LIMIT } },
      })
      .then((r) => r.data ?? null)
      .catch(() => null);
  // Read by everyone: a month plan is decided with planning rights (the API says who may),
  // and a post by hand waits for whoever may post it.
  const [decisions, posts, inReview] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/waiting-decisions", { params: { path } })
      .then((r) => r.data ?? null)
      .catch(() => null),
    publications !== undefined || !can(rights, "actions.execute")
      ? Promise.resolve(publications ?? null)
      : client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", { params: { path } })
          .then((r) => r.data ?? null)
          .catch(() => null),
    // Website changes are decided on their own page; Home also names one's own to fix.
    approver || informOthers ? changesInReview(client, org, brand) : Promise.resolve([]),
  ]);
  const planning = planningWaiting(decisions, base);
  const handPosts = handPostsWaiting(posts, rights, base);
  const reviews = reviewsWaiting(inReview ?? [], rights, me.id);
  const changes = inReview ? reviews.forYou : null;
  if (!approver && planning.length === 0 && handPosts.length === 0) {
    const pending = informOthers ? await readPending() : [];
    return {
      decides: false,
      approvals: pending,
      full: (pending?.length ?? 0) >= WAITING_LIMIT,
      others: reviews.yours,
      drafts: [],
      reviews,
      counts: waitingCounts(pending, [], [], []),
    };
  }
  const studio = <S extends "in_review" | "in_qa">(status: S) => ({ params: { path, query: { status, limit: STUDIO_WAITING_LIMIT } } });
  const none = Promise.resolve(null);
  const [pending, claims, briefs, masters, adaptations] = await Promise.all([
    readPending(),
    approver
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/claims", { params: { path } })
          .then((r) => r.data ?? null)
          .catch(() => null)
      : Promise.resolve([]),
    approver
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", studio("in_review"))
          .then((r) => r.data ?? null)
          .catch(() => null)
      : none,
    approver
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content", studio("in_qa"))
          .then((r) => r.data ?? null)
          .catch(() => null)
      : none,
    approver
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", studio("in_qa"))
          .then((r) => r.data ?? null)
          .catch(() => null)
      : none,
  ]);
  const approvals = pending ? decidableBy(pending, me.id, rights) : null;
  // Studio kinds come from the Studio lists, planning from `/waiting-decisions`: none twice.
  const studioDrafts = approver ? studioWaiting({ briefs, masters, adaptations }, me.id, rights, base) : [];
  const drafts = studioDrafts ? [...studioDrafts, ...planning, ...handPosts] : null;
  return {
    decides: true,
    approvals,
    // The API gave its most: there may be more than counted.
    full: (pending?.length ?? 0) >= WAITING_LIMIT,
    others:
      (pending && approvals ? pending.filter((a) => ownRequest(a.action_request, me.id) && !approvals.includes(a)).length : 0) +
      reviews.yours,
    drafts,
    reviews,
    counts: waitingCounts(approvals, claims, drafts, changes),
  };
}

/** The top bar's number: null (no badge) when nothing could be read or nothing is for this person. */
export function waitingBadge(w: Awaited<ReturnType<typeof readWaiting>>): number | null {
  if (!w.decides) return null;
  const { approvals, statements, drafts, changes } = w.counts;
  if (approvals === null && statements === null && drafts === null && changes === null) return null;
  return w.full ? WAITING_LIMIT + w.counts.total : w.counts.total;
}

/** The API's own count of what waits (`GET .../waiting-count`, mos.api.waiting). */
export type WaitingCount = { decides: boolean; total: number; full: boolean };

/** The top bar's number from the API's count, as `waitingBadge` gives it from the lists. */
export function waitingBadgeOf(count: WaitingCount | null): number | null {
  if (!count || !count.decides) return null;
  return count.full ? WAITING_LIMIT + count.total : count.total;
}

/**
 * The top bar's number in one request: the API counts what `readWaiting` reads from eight or
 * more lists (with the same rights and brand limits), so fast clicking through brand pages
 * stays inside the per-person request limit. A failure gives no number, not a zero.
 */
export async function readWaitingBadge(client: ApiClient, org: string, brand: string): Promise<number | null> {
  const count = await client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/waiting-count", { params: { path: { org_id: org, brand_id: brand } } })
    .then((r) => r.data ?? null)
    .catch(() => null);
  return waitingBadgeOf(count);
}
