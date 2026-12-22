"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { accountCurrency, audienceRefused, changeBody, decisionBody, draftBody } from "@/lib/ads";
import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/ads`;

// Codes said here for paid campaigns (other modules share some of them).
const ADS_MESSAGES: Record<string, string> = {
  version_conflict: "Someone changed this campaign since the page loaded. Refresh the page and try again.",
  people_only: "Only a person launches or changes a paid campaign here.",
  not_an_ad_account: "That account does not run paid campaigns.",
  currency_mismatch: "Use the ad account's own currency.",
  unknown_objective: "The platform has no such aim (campaign objective). Leave it empty for the platform's first.",
  budget_kind_not_offered: "The platform does not offer that kind of budget.",
  invalid_schedule: "The days do not work: the first day comes before the last, and a campaign runs at most a year.",
  unknown_data_ref: "One of the numbers under Based on does not exist in your organization.",
  not_a_draft: "Only a draft can be changed, launched or cancelled.",
  checks_failed: "Not every check passes yet. Fix what fails and run the checks again.",
  not_active: "Only an active campaign can be paused.",
  not_paused: "Only a paused campaign can be resumed.",
  not_running: "Only an active or paused campaign's budget changes.",
  campaign_ended: "The campaign's last day has passed: it has ended, so nothing changes it any more.",
  budget_too_large:
    "That is more than any budget can hold, counting what the platform may spend past a daily budget. Write a smaller amount or fewer days.",
  learning_period: "The campaign is still settling in on the platform: only a pause or a resume changes it until then.",
  decision_in_flight: "Another decision on this campaign is still running. Wait for it to finish.",
  budget_unchanged: "That is the budget it has now.",
  audience_not_offered: "The platform does not take that audience. Google reaches ages in its ranges and takes no languages.",
  audience_unchanged: "That is the audience it reaches now.",
  creative_unchanged: "The ad shows that creative now.",
  creative_not_approved: "Choose creative that is approved and passed its checks.",
  creative_not_usable: "That creative cannot make an ad: it needs text and stored JPEG or PNG images.",
  no_ad_group: "No ad group was made here for this campaign, so there is nothing to change.",
  no_ad: "The campaign has no ad made here to replace.",
  ads_not_built: "Ads for this platform and objective are not made here yet.",
  not_alerted: "This day raised no alert.",
  already_acknowledged: "Someone already acknowledged this alert.",
  budget_reached:
    "A hard budget over this campaign is spent for now, so it stays paused. Your Super Admin raises the budget before it resumes.",
};

function problem(error: unknown): FormState {
  const state = problemState(error);
  const code = isProblem(error) ? error.code : "";
  if (code === "currency_mismatch" && isProblem(error)) {
    // The API names the account's currency ("the ad account spends in USD, not INR").
    const spends = accountCurrency(error.detail, error.title);
    if (spends) return { ...state, error: `This ad account spends in ${spends}. Write the budget in ${spends}.` };
  }
  if (code === "audience_not_offered" && isProblem(error)) {
    // The API lists what of the audience the platform does not take.
    const refused = audienceRefused(error.detail);
    if (refused) return { ...state, error: refused };
  }
  return ADS_MESSAGES[code] ? { ...state, error: ADS_MESSAGES[code] } : state;
}

/** A draft from approved creative on one of the brand's ad accounts, with why to launch it. */
export async function draftCampaign(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const body = draftBody(form);
  if ("error" in body) return { error: body.error };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns", {
    params: { path: { org_id: org, brand_id: brand } },
    body,
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.campaign.id}`);
}

type Path = { org_id: string; brand_id: string; campaign_id: string };
const pathOf = (org: string, brand: string, campaign: string): Path => ({ org_id: org, brand_id: brand, campaign_id: campaign });

export async function recheckCampaign(org: string, brand: string, campaign: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const here = `${root(org, brand)}/${campaign}`;
  const client = await api(here);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/checks", {
    params: { path: pathOf(org, brand, campaign) },
  });
  if (result.error) return problem(result.error);
  revalidatePath(here);
  return { ok: result.data.checks_passed ? "Every check passes." : "Some checks still fail." };
}

/**
 * Asks the Action Gateway, as you, to launch the draft: the most it can cost is held in
 * every budget around it, then the campaign is made paused, read back and turned on.
 */
export async function launchCampaign(org: string, brand: string, campaign: string, _prev: FormState, form: FormData): Promise<FormState> {
  const here = `${root(org, brand)}/${campaign}`;
  const client = await api(here);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/launch", {
    params: { path: pathOf(org, brand, campaign) },
    body: { version: Number(text(form, "version")) },
  });
  if (result.error) return problem(result.error);
  revalidatePath(here);
  const c = result.data;
  // The page shows the stored reason beside the campaign's status; saying it here too would repeat it.
  if (c.status === "draft") return { error: c.reason ? "Not launched: the reason is shown at the top of the page." : "Your rules, AI permissions or budgets did not allow this launch." };
  if (c.launch_state === "awaiting_approval") return { ok: "Waiting for an approval: it launches once someone approves it." };
  return { ok: "Launching: the platform makes it paused, and it is switched on once that is confirmed." };
}

/** Changes a draft (its link, budget or days); its checks run again. */
export async function changeDraft(
  org: string,
  brand: string,
  campaign: string,
  currency: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const body = changeBody(form, currency);
  if ("error" in body) return { error: body.error };
  const here = `${root(org, brand)}/${campaign}`;
  const client = await api(here);
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}", {
    params: { path: pathOf(org, brand, campaign) },
    body,
  });
  if (result.error) return problem(result.error);
  revalidatePath(here);
  return { ok: result.data.checks_passed ? "Saved. Every check passes now." : "Saved. Some checks still fail." };
}

export async function cancelCampaign(org: string, brand: string, campaign: string, _prev: FormState, form: FormData): Promise<FormState> {
  const here = `${root(org, brand)}/${campaign}`;
  const client = await api(here);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/cancel", {
    params: { path: pathOf(org, brand, campaign) },
    body: { version: Number(text(form, "version")) },
  });
  if (result.error) return problem(result.error);
  revalidatePath(here);
  return { ok: "Cancelled. Its launch decision is withdrawn." };
}

/** A pause, a resume or a new budget, with why, on what data and what it expects. */
export async function decideCampaign(
  org: string,
  brand: string,
  campaign: string,
  currency: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const body = decisionBody(form, currency);
  if ("error" in body) return { error: body.error };
  const here = `${root(org, brand)}/${campaign}`;
  const client = await api(here);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-campaigns/{campaign_id}/decisions", {
    params: { path: pathOf(org, brand, campaign) },
    body,
  });
  if (result.error) return problem(result.error);
  revalidatePath(here);
  const d = result.data;
  if (d.status === "rejected") return { error: d.reason ?? "Your rules, AI permissions or budgets did not allow this decision." };
  if (d.reason) return { ok: `Asked. ${d.reason}` };
  return { ok: "Asked: the platform's campaign is changed and read back next." };
}

/** A person looked at a day that spent past what was reserved, and says what they found. */
export async function acknowledgeSpendCheck(org: string, brand: string, check: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/spend-checks/{check_id}/acknowledge", {
    params: { path: { org_id: org, brand_id: brand, check_id: check } },
    body: { note: text(form, "note").trim() },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Acknowledged. It no longer shows on the home page." };
}
