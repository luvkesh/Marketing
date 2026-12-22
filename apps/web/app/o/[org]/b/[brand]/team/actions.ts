"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { config } from "@/lib/config";
import { type FormState, problemState, text } from "@/lib/form";
import { invitationLink, parseRoleChoice, type Role, ROLES } from "@/lib/team";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/team`;

/** What the inviter is told: a new link, or an invitation that replaced an open one, says the old link is dead. */
function inviteMessage(email: string, renew: boolean, replaced: boolean): string {
  if (renew) return `New link for ${email} made. The earlier link no longer works.`;
  if (replaced) return `Invitation for ${email} created. It replaces the earlier invitation to this address, whose link no longer works.`;
  return `Invitation for ${email} created.`;
}

/** Creates an invitation and shows its link once: no email is sent yet. */
export async function invite(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const email = text(form, "email");
  const role = text(form, "role");
  if (!email) return { error: "Enter their email address." };
  if (!ROLES.some((r) => r.value === role)) return { error: "Choose a role." };
  const some = text(form, "brands") === "some";
  const brandIds = form.getAll("brand_id").map(String).filter(Boolean);
  if (some && brandIds.length === 0) return { error: "Choose at least one brand, or all brands." };
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/invitations", {
    params: { path: { org_id: org } },
    body: { email, role: role as Role, brand_ids: some ? brandIds : null },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  const created = result.data;
  const address = created.invitation.email;
  return {
    ok: inviteMessage(address, text(form, "renew") === "1", created.replaced ?? false),
    reveal: {
      label: "Invitation link",
      value: invitationLink(config().webUrl, org, created.invitation.id, created.token),
      hint: "Send this link to them. It is shown only once and works for 7 days, for that email address only.",
    },
  };
}

export async function withdrawInvitation(
  org: string,
  brand: string,
  invitation: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/invitations/{invitation_id}/revoke", {
    params: { path: { org_id: org, invitation_id: invitation } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}?done=withdrawn`);
}

/**
 * Changes what a member may do: their role (built-in or one of the business's own) and the
 * brands they work on. Giving a role that can approve or administer asks for a second factor
 * (the API checks).
 */
export async function changeAccess(
  org: string,
  brand: string,
  membership: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const choice = text(form, "role");
  // The role they hold now is sent only when it changes: a brands-only save keeps it, even
  // one that can no longer be given (retired), and asks for no second factor.
  const same = choice !== "" && choice === text(form, "current_role");
  const role = same ? {} : parseRoleChoice(choice);
  if (!role) return { error: "Choose a role." };
  const some = text(form, "brands") === "some";
  const brandIds = form.getAll("brand_id").map(String).filter(Boolean);
  if (some && brandIds.length === 0) return { error: "Choose at least one brand, or all brands." };
  const client = await api(path(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/members/{membership_id}", {
    params: { path: { org_id: org, membership_id: membership } },
    body: { ...role, brand_ids: some ? brandIds : null },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}?done=access`);
}

export async function setMemberStatus(
  org: string,
  brand: string,
  membership: string,
  status: "active" | "revoked",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  // Restoring someone whose role was retired meanwhile brings them back with another.
  const picked = form.has("role") ? parseRoleChoice(text(form, "role")) : {};
  if (!picked) return { error: "Choose a role." };
  const client = await api(path(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/members/{membership_id}", {
    params: { path: { org_id: org, membership_id: membership } },
    body: { status, ...picked },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}?done=${status === "revoked" ? "removed" : "restored"}`);
}

/**
 * Leaves the business: the person's own membership is removed (a Super Admin only while
 * another Super Admin stays: the API answers `last_owner` otherwise). They can no longer
 * open it, so they go to their list of businesses.
 */
export async function leaveBusiness(
  org: string,
  brand: string,
  membership: string,
  name: string | null,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/members/{membership_id}", {
    params: { path: { org_id: org, membership_id: membership } },
    body: { status: "revoked" },
  });
  if (result.error) return problemState(result.error);
  redirect(`/o?${new URLSearchParams({ notice: "left", ...(name ? { business: name } : {}) }).toString()}`);
}
