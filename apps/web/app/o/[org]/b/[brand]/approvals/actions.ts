"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { REJECT_REASON_NEEDED, selfApproveTicked, tickedApprovals, TOGETHER_MAX } from "@/lib/approvals";
import { type FormState, optional, problemState } from "@/lib/form";
import { digestPayload } from "@/lib/scheduled-tasks";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/approvals`;

export async function decideApproval(
  org: string,
  brand: string,
  approval: string,
  decision: "approve" | "reject",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const comment = optional(form, "comment")?.trim() || null;
  if (decision === "reject" && comment === null) return { error: REJECT_REASON_NEEDED };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals/{approval_id}/decision", {
    params: { path: { org_id: org, brand_id: brand, approval_id: approval } },
    body: { decision, comment, self_approve: decision === "approve" && selfApproveTicked(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  // The decided request leaves the waiting list, taking its form along, so the page itself
  // confirms the decision.
  redirect(`${base(org, brand)}?decided=${decision === "approve" ? "approved" : "rejected"}`);
}

export async function approveTogether(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const ids = tickedApprovals(form);
  if (ids.length === 0) return { error: "Tick at least one request first." };
  if (ids.length > TOGETHER_MAX) return { error: `Tick at most ${TOGETHER_MAX} requests at a time.` };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals/approve-together", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { approval_ids: ids },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}?decided=together-${ids.length}`);
}

/** Turns on the signed-in person's own daily email of what waits for them. */
export async function emailMeDaily(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const made = digestPayload(form);
  if ("error" in made) return { error: made.error };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", {
    params: { path: { org_id: org, brand_id: brand } },
    body: made.body,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}?decided=digest-on`);
}

/** Saves the signed-in person's own WhatsApp number for notices, with their yes. */
export async function saveMyNumber(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/my-notice-channels/whatsapp", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { phone: optional(form, "phone") ?? "", consent: form.get("consent") === "yes" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}?decided=number-saved`);
}

/** Removes the signed-in person's own WhatsApp number; their WhatsApp digest stops. */
export async function removeMyNumber(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/my-notice-channels/whatsapp", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}?decided=number-removed`);
}

/** Turns on the signed-in person's own daily WhatsApp message of what waits for them. */
export async function whatsappMeDaily(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const made = digestPayload(form, "whatsapp");
  if ("error" in made) return { error: made.error };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", {
    params: { path: { org_id: org, brand_id: brand } },
    body: made.body,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}?decided=whatsapp-on`);
}
