"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type Budget, budgetProblem, readBudgetForm, readChangeForm } from "@/lib/budgets";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { formatMinor } from "@/lib/money";

const path = (org: string, brand: string) => `/o/${org}/b/${brand}/budgets`;

/** Making a budget is the owner's, after a second factor (the API asks for it). */
export async function createBudget(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const parsed = readBudgetForm(form, brand);
  if (parsed.error !== undefined) return { error: parsed.error };
  const client = await api(path(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/budgets", {
    params: { path: { org_id: org } },
    body: parsed.body,
  });
  if (result.error) return budgetProblem(result.error);
  revalidatePath(path(org, brand));
  redirect(`${path(org, brand)}/${result.data.id}?done=created`);
}

/** Lowering or tightening applies at once; raising, softening or unprotecting asks the
 * owner for a second factor first. */
export async function changeBudget(
  org: string,
  brand: string,
  budget: Pick<Budget, "id" | "currency" | "version">,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const parsed = readChangeForm(form, budget);
  if (parsed.error !== undefined) return { error: parsed.error };
  const here = `${path(org, brand)}/${budget.id}`;
  const client = await api(here);
  const result = await client.PATCH("/api/v1/orgs/{org_id}/budgets/{budget_id}", {
    params: { path: { org_id: org, budget_id: budget.id } },
    body: parsed.body,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(here);
  if (result.data.version === budget.version) return { ok: "Nothing changed." };
  return {
    ok: `Saved as version ${result.data.version}: ${formatMinor(result.data.limit_minor, result.data.currency)}, ${
      result.data.hard ? "hard" : "soft"
    }${result.data.protected ? ", protected" : ""}.`,
  };
}

export async function retireBudget(
  org: string,
  brand: string,
  budget: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const version = Number(text(form, "version"));
  const here = `${path(org, brand)}/${budget}`;
  const client = await api(here);
  const result = await client.POST("/api/v1/orgs/{org_id}/budgets/{budget_id}/retire", {
    params: { path: { org_id: org, budget_id: budget } },
    body: { version, note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path(org, brand));
  redirect(`${here}?done=retired`);
}
