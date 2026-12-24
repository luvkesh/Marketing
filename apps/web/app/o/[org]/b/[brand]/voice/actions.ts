"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { MAX_TERM, parseTerms } from "@/lib/voice";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/voice`;

export async function addTheme(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const name = text(form, "name");
  const terms = parseTerms(text(form, "terms"));
  if (!name) return { error: "Give the theme a name." };
  if (terms.length === 0) return { error: "Add at least one word or phrase." };
  if (terms.length > 10) return { error: "Use at most 10 words or phrases." };
  if (terms.some((t) => t.length > MAX_TERM)) return { error: `Each word or phrase can be at most ${MAX_TERM} characters.` };
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/voc-themes", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { name, terms },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  return { ok: `Counting "${result.data.name}".` };
}

export async function archiveTheme(
  org: string,
  brand: string,
  themeId: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(path(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/voc-themes/{theme_id}", {
    params: { path: { org_id: org, brand_id: brand, theme_id: themeId } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  return { ok: "No longer counted." };
}
