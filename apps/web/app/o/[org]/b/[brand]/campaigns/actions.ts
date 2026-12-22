"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { CANCEL_WITH_CAMPAIGN, campaignFields, campaignProblem, entryRanges, finishedQuery } from "@/lib/campaigns";
import { type FormState, optional, problemState } from "@/lib/form";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/campaigns`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function createCampaign(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns", {
    params: { path: path(org, brand) },
    body: campaignFields(form),
  });
  if (result.error) return campaignProblem(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Campaign "${result.data.name}" added.` };
}

export async function editCampaign(
  org: string,
  brand: string,
  campaign: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}", {
    params: { path: { ...path(org, brand), campaign_id: campaign } },
    body: campaignFields(form),
  });
  if (result.error) return campaignProblem(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Saved." };
}

const MOVED = {
  active: "Started.",
  on_hold: "On hold.",
  completed: "Completed.",
  cancelled: "Cancelled.",
} as const;

export async function moveCampaign(
  org: string,
  brand: string,
  campaign: string,
  to: keyof typeof MOVED,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}/status", {
    params: { path: { ...path(org, brand), campaign_id: campaign } },
    body: { status: to, reason: optional(form, "reason") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  if (to === "completed") redirect(`${base(org, brand)}?${finishedQuery(result.data.name, to)}`);
  if (to !== "cancelled") return { ok: MOVED[to] };
  const posts = await cancelPosts(client, org, brand, result.data, form.get("cancel_posts") === "on");
  revalidatePath(`/o/${org}/b/${brand}/calendar`, "layout");
  // The tile leaves this list, and its form's message with it: the page says what happened.
  redirect(`${base(org, brand)}?${finishedQuery(result.data.name, to, posts)}`);
}

/**
 * A cancelled campaign's posts on the Calendar. With `cancel`, its ideas and planned posts are
 * cancelled too, each through the entry's own status change (kept in its history, with the
 * campaign's reason); otherwise they are only counted, so the message says they stay planned.
 * Posts already in production or ready are left for a person to decide.
 */
async function cancelPosts(
  client: Awaited<ReturnType<typeof api>>,
  org: string,
  brand: string,
  campaign: { id: string; name: string; start_date: string; end_date?: string | null; status_reason?: string | null },
  cancel: boolean,
): Promise<{ cancelled: number; failed: number; kept: number; left: number }> {
  const out = { cancelled: 0, failed: 0, kept: 0, left: 0 };
  for (const range of entryRanges(campaign.start_date, campaign.end_date)) {
    const listed = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
      params: { path: path(org, brand), query: { ...range, campaign_id: campaign.id } },
    });
    if (listed.error) continue;
    for (const e of listed.data) {
      if (e.status === "cancelled") continue;
      if (!CANCEL_WITH_CAMPAIGN.includes(e.status)) {
        out.kept += 1;
        continue;
      }
      if (!cancel) {
        out.left += 1;
        continue;
      }
      const moved = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}/status", {
        params: { path: { ...path(org, brand), entry_id: e.id } },
        body: {
          version: e.version,
          status: "cancelled",
          reason: `The campaign ${campaign.name} was cancelled${campaign.status_reason ? `: ${campaign.status_reason}` : ""}`.slice(0, 1000),
        },
      });
      if (moved.error) out.failed += 1;
      else out.cancelled += 1;
    }
  }
  return out;
}

/**
 * Reuse what worked: a new planned campaign like this one on new dates, with its posts
 * planned again on the Calendar. Nothing is published and no content is copied.
 */
export async function repeatCampaign(
  org: string,
  brand: string,
  campaign: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/campaigns/{campaign_id}/repeat", {
    params: { path: { ...path(org, brand), campaign_id: campaign } },
    body: { start_date: optional(form, "start_date"), with_posts: form.get("with_posts") === "on" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  revalidatePath(`/o/${org}/b/${brand}/calendar`);
  const { campaign: made, posts_planned: posts, left_out: left } = result.data;
  const planned = posts === 0 ? "" : posts === 1 ? " 1 post is planned again on the Calendar." : ` ${posts} posts are planned again on the Calendar.`;
  const starts = new Date(`${made.start_date}T00:00:00Z`).toLocaleDateString("en-IN", { timeZone: "UTC", dateStyle: "medium" });
  return { ok: `"${made.name}" added, starting ${starts}.${planned}${left.length ? ` Left out: ${left.join(" ")}` : ""}` };
}
