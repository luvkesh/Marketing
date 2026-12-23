import "server-only";

import type { ApiClient } from "@mos/api-client";

import type { ChangeInReview } from "./sites";

/**
 * The brand's website changes waiting for a person's review (status in_review), on every
 * site, oldest first. They are decided on their own page, not through the Action Gateway,
 * so Approvals and Home read them here to point the reviewer at them. Null when they could
 * not be read.
 */
export async function changesInReview(client: ApiClient, org: string, brand: string): Promise<ChangeInReview[] | null> {
  try {
    const path = { org_id: org, brand_id: brand };
    const { data: sites } = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites", { params: { path } });
    if (!sites) return null;
    const lists = await Promise.all(
      sites.map(async (site) => {
        const { data: rows } = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes", {
          params: { path: { ...path, site_id: site.id }, query: { status: "in_review" } },
        });
        return (rows ?? []).map((change) => ({ site: { id: site.id, name: site.name }, change }));
      }),
    );
    return lists.flat().sort((a, b) => (a.change.submitted_at ?? "").localeCompare(b.change.submitted_at ?? ""));
  } catch {
    return null;
  }
}
