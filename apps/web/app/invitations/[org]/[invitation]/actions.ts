"use server";

import { isProblem } from "@mos/api-client";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";
import { invitationProblem } from "@/lib/team";

import { invitationPath } from "./path";

export async function acceptInvitation(
  org: string,
  invitation: string,
  token: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(invitationPath(org, invitation, token));
  const result = await client.POST("/api/v1/invitations/accept", {
    body: { organization_id: org, invitation_id: invitation, token },
  });
  if (result.error) {
    const code = isProblem(result.error) ? result.error.code : undefined;
    if (code === "wrong_account") return problemState(result.error);
    if (result.response.status === 404 || result.response.status === 409) return { error: invitationProblem(code) };
    return problemState(result.error);
  }
  redirect(`/o/${result.data.organization_id}`);
}
