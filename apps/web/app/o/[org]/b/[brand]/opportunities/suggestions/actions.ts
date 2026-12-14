"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/opportunities`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function askForSuggestions(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const focus = text(form, "focus").trim();
  if (focus.length > 500) return { error: "Keep the focus under 500 characters." };
  const client = await api(`${base(org, brand)}/suggestions`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/opportunity-suggestions", {
    params: { path: path(org, brand) },
    body: { focus: focus || null },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: "Asked. The candidates appear below when the opportunity analyst has read the findings." };
}

export async function decideCandidate(
  org: string,
  brand: string,
  suggestion: string,
  index: number,
  accept: boolean,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/suggestions/${suggestion}`);
  const params = { path: { ...path(org, brand), suggestion_id: suggestion, index } };
  const result = accept
    ? await client.POST(
        "/api/v1/orgs/{org_id}/brands/{brand_id}/opportunity-suggestions/{suggestion_id}/candidates/{index}/accept",
        { params },
      )
    : await client.POST(
        "/api/v1/orgs/{org_id}/brands/{brand_id}/opportunity-suggestions/{suggestion_id}/candidates/{index}/reject",
        { params, body: { note: optional(form, "note") } },
      );
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: accept ? "Accepted: the opportunity is recorded in your name and scored." : "Rejected." };
}
