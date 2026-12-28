"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { isProblem } from "@mos/api-client";

import { api } from "@/lib/api";
import {
  CLOSED_CODES,
  REJECT_REASON_NEEDED,
  requestExcerpt,
  selfApproveTicked,
  tickedApprovals,
  togetherProblem,
  TOGETHER_MAX,
  WITHDRAW_REASON_NEEDED,
} from "@/lib/approvals";
import { type FormState, optional, problemState } from "@/lib/form";
import { actionName } from "@/lib/names";
import { digestPayload } from "@/lib/scheduled-tasks";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/approvals`;
const daily = (org: string, brand: string) => `/o/${org}/b/${brand}/daily`;

export async function decideApproval(
  org: string,
  brand: string,
  approval: string,
  decision: "approve" | "reject" | "withdraw",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const comment = optional(form, "comment")?.trim() || null;
  if (decision === "withdraw" && comment === null) return { error: WITHDRAW_REASON_NEEDED };
  if (decision === "reject" && comment === null) return { error: REJECT_REASON_NEEDED };
  const client = await api(base(org, brand));
  // Withdrawing is the asker turning their own request down (the API records it so).
  const answer = decision === "approve" ? "approve" : "reject";
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals/{approval_id}/decision", {
    params: { path: { org_id: org, brand_id: brand, approval_id: approval } },
    body: { decision: answer, comment, self_approve: decision === "approve" && selfApproveTicked(form) },
  });
  if (result.error) {
    // Decided by someone else, expired or no longer valid: the card on screen is out of date,
    // so read the list again and say what happened above it.
    // From the one request's page (a digest's link), back to that page, which shows who
    // decided it (t4-7).
    if (isProblem(result.error) && CLOSED_CODES.includes(result.error.code)) {
      revalidatePath(base(org, brand));
      const back =
        optional(form, "from") === "request"
          ? `${base(org, brand)}/${approval}`
          : optional(form, "from") === "daily"
            ? daily(org, brand)
            : base(org, brand);
      redirect(`${back}?closed=${result.error.code}`);
    }
    return problemState(result.error);
  }
  revalidatePath(base(org, brand));
  // The decided request leaves the waiting list, taking its form along, so the page itself
  // confirms the decision.
  const done = { approve: "approved", reject: "rejected", withdraw: "withdrawn" }[decision];
  // From the morning page (The Daily Grow), back to it, which says so above its list.
  if (optional(form, "from") === "daily") {
    revalidatePath(daily(org, brand));
    redirect(`${daily(org, brand)}?decided=${done}#decided`);
  }
  redirect(`${base(org, brand)}?decided=${done}#decided`);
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
  if (result.error) {
    const state = problemState(result.error);
    const failed = isProblem(result.error) ? problemApproval(result.error.detail) : null;
    if (!failed) return state;
    // Name the request that stopped it (all or none: nothing was approved), and read the
    // list again so one that someone else decided leaves it.
    const named = await client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/approvals/{approval_id}", {
        params: { path: { org_id: org, brand_id: brand, approval_id: failed } },
      })
      .then((r) => r.data ?? null)
      .catch(() => null);
    const label = named
      ? [actionName(named.action_request.action_type), requestExcerpt(named.action_request.payload)]
          .filter(Boolean)
          .join(": ")
      : null;
    revalidatePath(base(org, brand));
    return { error: togetherProblem(state.error ?? "That did not work.", label) };
  }
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}?decided=together-${ids.length}#decided`);
}

/** The request a refused "approve together" names (`detail.approval_id`). */
function problemApproval(detail: unknown): string | null {
  if (typeof detail !== "object" || detail === null || !("approval_id" in detail)) return null;
  const id = (detail as { approval_id: unknown }).approval_id;
  return typeof id === "string" ? id : null;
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
  redirect(`${base(org, brand)}?decided=digest-on#decided`);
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
  redirect(`${base(org, brand)}?decided=number-saved#decided`);
}

/** Removes the signed-in person's own WhatsApp number; their WhatsApp digest stops. */
export async function removeMyNumber(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/my-notice-channels/whatsapp", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}?decided=number-removed#decided`);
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
  redirect(`${base(org, brand)}?decided=whatsapp-on#decided`);
}
