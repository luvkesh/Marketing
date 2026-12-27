import { PageHeader } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { channelLabel, formatLabel } from "@/lib/calendar";
import { goalKpi } from "@/lib/inspirations";
import { groupKpis } from "@/lib/kpi-groups";
import { can, rightsIn } from "@/lib/roles";

import { Creator, type CreatorChoices } from "./creator";

/**
 * Campaign creator: a campaign made of post series (a weekly theme, a build-up to a reveal,
 * explainers, a post before each event). With `?campaign=<id>`, a follow-up series for that
 * campaign. The API works out every day and topic; the form previews them before anything
 * is planned.
 */
export default async function CampaignCreator({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { org, brand } = await params;
  const campaignId = (await searchParams).campaign;
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/campaigns/creator${campaignId ? `?campaign=${campaignId}` : ""}`;
  const path = { org_id: org, brand_id: brand };
  const client = await api(here);
  const [objectives, kpis, channels, campaign, series, me] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", {
        params: { path },
      })
      .then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/kpis", { params: { path } }).then((r) => data(r, here)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-channels", {
        params: { path },
      })
      .then((r) => data(r, here)),
    campaignId
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}", { params: { path: { ...path, campaign_id: campaignId } } })
          .then((r) => data(r, here))
      : Promise.resolve(null),
    campaignId
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}/series", { params: { path: { ...path, campaign_id: campaignId } } })
          .then((r) => data(r, here))
      : Promise.resolve([]),
    client.GET("/api/v1/me").then((r) => data(r, here)),
  ]);
  const canPlan = can(rightsIn(me, org), "planning.write");
  const choices: CreatorChoices = {
    // Each goal's posts start on the goal's own number, by the rule the Studio uses (r1-03).
    objectives: objectives.filter((o) => o.status === "active").map((o) => ({ id: o.id, label: o.name, kpi: goalKpi(o) })),
    kpiGroups: groupKpis(kpis).map((g) => ({
      label: g.label,
      items: g.items.map((k) => ({ id: k.key, label: k.name })),
    })),
    channels: channels.map((c) => ({
      id: c.channel,
      label: channelLabel(c.channel),
      formats: c.formats.map((f) => ({ id: f, label: formatLabel(f) })),
    })),
  };
  const followUp = campaign
    ? {
        id: campaign.id,
        name: campaign.name,
        hasGoal: campaign.objective_ids.length > 0 && campaign.kpi_keys.length > 0,
        series: series.map((s) => s.name),
        // A follow-up is usually about the same thing as the series before it.
        theme: series.at(-1)?.theme ?? "",
        startDate: campaign.start_date,
      }
    : null;

  return (
    <>
      <PageHeader
        title={followUp ? `Add posts to ${followUp.name}` : "Campaign creator"}
        description={
          followUp
            ? "A follow-up series for this campaign, by default from the day after its last post."
            : "Plan a whole run of posts at once: every Friday for 8 weeks, a post before every match, or a mystery build-up to a new product followed by explainers."
        }
        actions={
          <Link href={`${base}/campaigns`} className="inline-flex items-center max-sm:min-h-11 pointer-coarse:min-h-11 text-sm font-medium text-accent-strong hover:underline">
            Back to Campaigns
          </Link>
        }
      />
      {canPlan ? (
        <Creator key={campaignId ?? "new"} org={org} brand={brand} choices={choices} followUp={followUp} />
      ) : (
        <p className="text-sm text-fg-muted">You can read campaigns. People who plan campaigns make series of posts.</p>
      )}
    </>
  );
}
