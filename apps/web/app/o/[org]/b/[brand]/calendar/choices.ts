import "server-only";

import type { ApiClient } from "@mos/api-client";

import { data } from "@/lib/api";
import type { BestTime } from "@/lib/best-time";
import { parentLabel } from "@/lib/campaigns";
import { groupKpis } from "@/lib/kpi-groups";
import { kpiName } from "@/lib/kpi-names";
import { dateRange } from "@/lib/periods";

import type { EntryChoices } from "./entry-fields";

export interface Names {
  objective: Map<string, string>;
  kpi: Map<string, string>;
  campaign: Map<string, string>;
  pillar: Map<string, string>;
  audience: Map<string, string>;
  opportunity: Map<string, string>;
}

/** What an entry can link to, and the names to show for links. */
export async function loadChoices(
  client: ApiClient,
  org: string,
  brand: string,
  returnTo: string,
): Promise<{ choices: EntryChoices; names: Names }> {
  const path = { org_id: org, brand_id: brand };
  const [objectives, kpis, channels, campaigns, strategies, audiences, open, planned, bestTimes] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-channels", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/strategies", { params: { path, query: { status: "approved", limit: 200 } } })
      .then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/audiences", { params: { path } }).then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities", { params: { path, query: { status: "open", limit: 200 } } })
      .then((r) => data(r, returnTo)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunities", { params: { path, query: { status: "planned", limit: 200 } } })
      .then((r) => data(r, returnTo)),
    // A hint only: the form works the same when it cannot be read.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publishing/best-times", { params: { path } })
      .then((r) => (r.data ?? []) as BestTime[])
      .catch((): BestTime[] => []),
  ]);
  const pillars = new Map<string, string>();
  for (const s of strategies) for (const p of s.pillars) if (!pillars.has(p.key)) pillars.set(p.key, p.name);
  const opportunities = [...open, ...planned];
  return {
    choices: {
      objectives: objectives.filter((o) => o.status === "active").map((o) => ({ id: o.id, label: o.name })),
      kpis: groupKpis(kpis).map((g) => ({ label: g.label, options: g.items.map((k) => ({ id: k.key, label: k.name })) })),
      channels,
      campaigns: campaigns
        .filter((c) => c.status !== "completed" && c.status !== "cancelled")
        .map((c) => ({ id: c.id, label: `${parentLabel(c)} (${dateRange(c.start_date, c.end_date)})` })),
      // Each strategy's themes with its days: the form offers those of the day picked (t1-11).
      pillars: strategies.flatMap((s) => s.pillars.map((p) => ({ id: p.key, label: p.name, start: s.period_start, end: s.period_end }))),
      audiences: audiences.filter((a) => a.status !== "archived").map((a) => ({ id: a.id, label: a.name })),
      opportunities: opportunities.map((o) => ({ id: o.id, label: o.topic })),
      bestTimes,
    },
    names: {
      objective: new Map(objectives.map((o) => [o.id, o.name])),
      kpi: new Map(kpis.map((k) => [k.key, kpiName(k.key, k.name)])),
      campaign: new Map(campaigns.map((c) => [c.id, c.name])),
      pillar: pillars,
      audience: new Map(audiences.map((a) => [a.id, a.name])),
      opportunity: new Map(opportunities.map((o) => [o.id, o.topic])),
    },
  };
}
