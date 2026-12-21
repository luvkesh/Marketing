import { api, data } from "@/lib/api";

/** The QA team's latest run on a version, and whether any reviewer is on. */
export async function qaTeamOf(
  client: Awaited<ReturnType<typeof api>>,
  org: string,
  brand: string,
  subject: "master_content" | "channel_adaptation",
  version: string,
) {
  const path = { org_id: org, brand_id: brand };
  const [runs, team] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/qa-team/runs", {
        params: { path, query: { subject_type: subject, subject_id: version } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/qa-team", { params: { path } }).then(data),
  ]);
  return { run: runs[0], teamOn: team.reviewers.some((r) => r.active) };
}
