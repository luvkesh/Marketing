"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState } from "@/lib/form";
import { quizFromForm } from "@/lib/quizzes";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/quizzes`;

/** A new quiz, saved as a draft; then its own page, to check it and put it live. */
export async function makeQuiz(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const parsed = quizFromForm(form);
  if ("error" in parsed) return { error: parsed.error };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/quizzes", {
    params: { path: { org_id: org, brand_id: brand } },
    body: parsed.body,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.id}?saved=1`);
}

/** Saves changes. Once live, each change is a new version; earlier answers keep theirs. */
export async function saveQuiz(org: string, brand: string, quiz: string, _prev: FormState, form: FormData): Promise<FormState> {
  const parsed = quizFromForm(form);
  if ("error" in parsed) return { error: parsed.error };
  const client = await api(`${root(org, brand)}/${quiz}`);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/quizzes/{quiz_id}", {
    params: { path: { org_id: org, brand_id: brand, quiz_id: quiz } },
    body: parsed.body,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/${quiz}`);
  return { ok: result.data.status === "draft" ? "Saved." : `Saved as version ${result.data.version}. It is on the page now.` };
}

/** Puts the quiz on its page, or ends it. */
export async function setQuizStatus(
  org: string,
  brand: string,
  quiz: string,
  status: "live" | "closed",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${quiz}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/quizzes/{quiz_id}/status", {
    params: { path: { org_id: org, brand_id: brand, quiz_id: quiz } },
    body: { status },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/${quiz}`);
  revalidatePath(root(org, brand));
  return { ok: status === "live" ? "It is live. Share its address." : "Ended. Its page now says so." };
}
