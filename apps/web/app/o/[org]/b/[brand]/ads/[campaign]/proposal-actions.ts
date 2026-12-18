"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

// Codes said here for the paid media agent's proposals.
const MESSAGES: Record<string, string> = {
  proposal_outdated: "The campaign changed since the agent suggested this, so it can no longer be approved.",
  already_decided: "Someone already decided on this suggestion. Refresh the page.",
  not_a_proposal: "Only the agent's suggestions are approved or rejected here.",
  version_conflict: "Someone changed this campaign since the page loaded. Refresh the page and try again.",
  people_only: "Only a person approves or rejects a suggestion.",
  decision_in_flight: "Another decision on this campaign is still running. Wait for it to finish.",
  learning_period: "The platform is still learning: only a pause or a resume changes the campaign until then.",
  not_active: "Only an active campaign can be paused.",
  not_paused: "Only a paused campaign can be resumed.",
  campaign_ended: "The campaign's last day has passed.",
  budget_reached:
    "A hard budget over this campaign is spent for now, so it stays paused. An owner raises the budget before it resumes.",
};

function problem(error: unknown): FormState {
  const state = problemState(error);
  const code = isProblem(error) ? error.code : "";
  return MESSAGES[code] ? { ...state, error: MESSAGES[code] } : state;
}

const here = (org: string, brand: string, campaign: string) => `/o/${org}/b/${brand}/ads/${campaign}`;

/** Approve the agent's suggestion: the Action Gateway is asked now, as you. */
export async function approveProposal(
  org: string,
  brand: string,
  campaign: string,
  decision: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const page = here(org, brand, campaign);
  const client = await api(page);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-decisions/{decision_id}/approve", {
    params: { path: { org_id: org, brand_id: brand, decision_id: decision } },
    body: { version: Number(text(form, "version")) },
  });
  if (result.error) return problem(result.error);
  revalidatePath(page);
  const d = result.data;
  if (d.status === "rejected") return { error: d.reason ?? "The Action Gateway did not allow this decision." };
  return { ok: "Approved and asked: the platform's campaign is changed and read back next." };
}

/** Reject the agent's suggestion: nothing changes on the campaign. */
export async function rejectProposal(
  org: string,
  brand: string,
  campaign: string,
  decision: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const page = here(org, brand, campaign);
  const client = await api(page);
  const note = text(form, "note");
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-decisions/{decision_id}/reject", {
    params: { path: { org_id: org, brand_id: brand, decision_id: decision } },
    body: { note: note || null },
  });
  if (result.error) return problem(result.error);
  revalidatePath(page);
  return { ok: "Rejected. The campaign stays as it is." };
}
