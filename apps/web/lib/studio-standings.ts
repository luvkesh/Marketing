import "server-only";

import type { ApiClient } from "@mos/api-client";

import { qaStanding, versionListBadge } from "./studio";

type Standing = "pending" | "passed" | "failed";
type Subject = "master_content" | "channel_adaptation";

/**
 * Where each version in QA stands with its own newest checks, read the way its own page reads
 * them, so a list of versions never says "Being checked" for one whose page says it failed or
 * passed (versionListBadge). A version whose checks cannot be read stays `pending`.
 */
export async function standingsOf(
  client: ApiClient,
  org: string,
  brand: string,
  subject: Subject,
  rows: readonly { id: string; status: string }[],
): Promise<Map<string, Standing>> {
  const path = { org_id: org, brand_id: brand };
  const read = await Promise.all(
    rows
      .filter((r) => r.status === "in_qa")
      .map((r) =>
        client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/qa-reviews", {
            params: { path, query: { subject_type: subject, subject_id: r.id } },
          })
          .then((res) => [r.id, res.data ? qaStanding(res.data) : "pending"] as const)
          .catch(() => [r.id, "pending"] as const),
      ),
  );
  return new Map<string, Standing>(read);
}

/** The list badge of a row, from the standings read by `standingsOf`. */
export function listBadgeOf(standings: ReadonlyMap<string, Standing>, row: { id: string; status: string }) {
  return versionListBadge(row.status, standings.get(row.id) ?? "pending");
}
