"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/team/roles`;

function rights(form: FormData): string[] {
  return [...new Set(form.getAll("right").map(String).filter(Boolean))];
}

/** Makes one of the business's own roles. A role with approving or admin rights asks for a second factor. */
export async function createRole(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const name = text(form, "name");
  const permissions = rights(form);
  if (!name) return { error: "Give the role a name." };
  if (permissions.length === 0) return { error: "Tick at least one right." };
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/roles", {
    params: { path: { org_id: org } },
    body: { name, permissions },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}/team`, "layout");
  redirect(`${path(org, brand)}?done=role-created`);
}

/** Renames a role or changes its rights; everyone holding it gets the change at once. */
export async function saveRole(
  org: string,
  brand: string,
  role: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const name = text(form, "name");
  const permissions = rights(form);
  if (!name) return { error: "Give the role a name." };
  if (permissions.length === 0) return { error: "Tick at least one right." };
  const client = await api(path(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/roles/{role_id}", {
    params: { path: { org_id: org, role_id: role } },
    body: { name, permissions },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}/team`, "layout");
  redirect(`${path(org, brand)}?done=role-saved`);
}

/** Retires a role. The API refuses while someone still holds it. */
export async function archiveRole(
  org: string,
  brand: string,
  role: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/roles/{role_id}/archive", {
    params: { path: { org_id: org, role_id: role } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}/team`, "layout");
  redirect(`${path(org, brand)}?done=role-archived`);
}

/** Whether someone other than the writer approves content (ADR-047). Turning it off asks for a second factor. */
export async function setSecondApprover(
  org: string,
  brand: string,
  required: boolean,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/second-approver", {
    params: { path: { org_id: org } },
    body: { required },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  redirect(`${path(org, brand)}?done=${required ? "second-person-on" : "second-person-off"}`);
}
