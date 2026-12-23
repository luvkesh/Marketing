"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { ADMIN_SIGN_IN, adminApi, clearAdminSession } from "@/lib/admin";
import { type FormState, text } from "@/lib/form";
import { ADMIN_MESSAGES } from "@/lib/tenants";

function refused(error: unknown, own: Record<string, string> = {}): FormState {
  const code = isProblem(error) ? error.code : "";
  return { error: own[code] ?? ADMIN_MESSAGES[code] ?? "That did not work. Try again." };
}

/** Suspends or resumes one organization, with the reason kept in its audit log. */
export async function changeTenant(
  orgId: string,
  change: "suspend" | "resume",
  _state: FormState,
  form: FormData,
): Promise<FormState> {
  const reason = text(form, "reason");
  if (reason.length < 3) return { error: ADMIN_MESSAGES.validation_failed };
  const client = await adminApi();
  const options = { params: { path: { org_id: orgId } }, body: { reason } };
  const { error, response } =
    change === "suspend"
      ? await client.POST("/admin/v1/tenants/{org_id}/suspend", options)
      : await client.POST("/admin/v1/tenants/{org_id}/resume", options);
  // The sign-in is too old for the admin API: sign in again (always with a second factor).
  if (response.status === 401) redirect(ADMIN_SIGN_IN);
  if (error !== undefined) return refused(error);
  revalidatePath("/admin");
  revalidatePath(`/admin/tenants/${orgId}`);
  return {
    ok:
      change === "suspend"
        ? "Suspended. Its members are shut out and nothing it does reaches a platform until you resume it."
        : "Resumed. Its members have access again; pauses they set stay as they were.",
  };
}

/** Puts an organization on a plan, with the reason kept in its audit log. */
export async function setPlan(orgId: string, _state: FormState, form: FormData): Promise<FormState> {
  const planKey = text(form, "plan_key");
  const reason = text(form, "reason");
  if (!planKey) return { error: "Choose a plan." };
  if (reason.length < 3) return { error: ADMIN_MESSAGES.validation_failed };
  const client = await adminApi();
  const { error, response } = await client.PUT("/admin/v1/tenants/{org_id}/plan", {
    params: { path: { org_id: orgId } },
    body: { plan_key: planKey, reason },
  });
  if (response.status === 401) redirect(ADMIN_SIGN_IN);
  // On this form "not found" is the plan (the business itself was found to show the page).
  if (error !== undefined) return refused(error, { not_found: "That plan no longer exists. Refresh the page." });
  revalidatePath("/admin");
  revalidatePath(`/admin/tenants/${orgId}`);
  return { ok: "Plan changed. New limits apply from now; nothing already in use is removed." };
}

/** Closes a business's open plan request without changing its plan, with the reason kept in its audit log. */
export async function declinePlanRequest(orgId: string, _state: FormState, form: FormData): Promise<FormState> {
  const reason = text(form, "reason");
  if (reason.length < 3) return { error: ADMIN_MESSAGES.validation_failed };
  const client = await adminApi();
  const { error, response } = await client.POST("/admin/v1/tenants/{org_id}/plan-request/decline", {
    params: { path: { org_id: orgId } },
    body: { reason },
  });
  if (response.status === 401) redirect(ADMIN_SIGN_IN);
  if (error !== undefined) return refused(error, { not_found: "That request is no longer open. Refresh the page." });
  revalidatePath("/admin");
  revalidatePath(`/admin/tenants/${orgId}`);
  // The form goes with the request, so the page says it was declined.
  redirect(`/admin/tenants/${orgId}?declined=1`);
}

export async function signOutAdmin(): Promise<void> {
  await clearAdminSession();
  redirect("/");
}
