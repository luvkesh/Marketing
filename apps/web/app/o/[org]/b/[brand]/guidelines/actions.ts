"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/guidelines`;

export async function confirmSection(
  org: string,
  brand: string,
  section: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const body = text(form, "text");
  if (!body) return { error: "Write the guideline before confirming it." };
  if (body.length > 20000) return { error: "A section can be at most 20,000 characters long." };
  // The words already confirmed, sent with the form: the same words again are not a new version.
  if (form.has("current") && body === text(form, "current")) return { ok: "No changes to save." };
  const client = await api(path(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/guidelines/{section}", {
    params: { path: { org_id: org, brand_id: brand, section } },
    body: { content: { text: body } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  return { ok: `Confirmed as version ${result.data.version}.` };
}

export async function decideProposal(
  org: string,
  brand: string,
  proposal: string,
  accept: boolean,
  _prev: FormState,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/guidelines/proposals/{proposal_id}/decision",
    { params: { path: { org_id: org, brand_id: brand, proposal_id: proposal } }, body: { accept } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  return { ok: accept ? "Accepted." : "Rejected." };
}
