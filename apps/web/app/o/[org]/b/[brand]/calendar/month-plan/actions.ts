"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { pace } from "@/lib/month-kits";
import { monthStart } from "@/lib/monthly-plans";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/calendar`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

/** One click: asks for the month's ideas, strategy and calendar, then opens its page. */
export async function planMyMonth(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const goal = text(form, "objective_id");
  if (!goal) return { error: "Choose a goal." };
  const month = monthStart(text(form, "month"));
  if (!month) return { error: "Choose a month." };
  const wanted = pace(text(form, "entries_wanted"));
  if (wanted === null) return { error: "Ask for 1 to 60 posts." };
  const client = await api(`${base(org, brand)}/month-plan`);
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/month-kits",
    {
      params: { path: path(org, brand) },
      body: { month, objective_id: goal, entries_wanted: wanted },
    },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  redirect(`${base(org, brand)}/month-plan/${result.data.id}`);
}

export async function decideMonth(
  org: string,
  brand: string,
  kit: string,
  approve: boolean,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/month-plan/${kit}`);
  const route = approve
    ? "/api/v1/orgs/{org_id}/brands/{brand_id}/month-kits/{kit_id}/approve"
    : "/api/v1/orgs/{org_id}/brands/{brand_id}/month-kits/{kit_id}/reject";
  const result = await client.POST(route, {
    params: { path: { ...path(org, brand), kit_id: kit } },
    body: { note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  return {
    ok: approve
      ? "Approved. Your month is on the calendar."
      : "Rejected. Nothing was added.",
  };
}

/** After the month is on the calendar: your AI team makes every post of it (each brief is
 * drafted and sent for approval; each approval starts the next writer). Posts that already
 * have a brief are left as they are. */
export async function makeAllPosts(
  org: string,
  brand: string,
  entries: string[],
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/month-plan`);
  let started = 0;
  let skipped = 0;
  for (const entry of entries) {
    const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts", {
      params: { path: path(org, brand) },
      body: { calendar_entry_id: entry, inspiration_ids: [] },
    });
    if (!result.error) started += 1;
    else if (result.response.status === 409) skipped += 1;
    else return problemState(result.error);
  }
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  const kept = skipped ? ` ${skipped} already had a brief and were left as they are.` : "";
  return {
    ok: `Your AI team drafted ${started} briefs and sent them for approval.${kept} Approve each one and it writes the post.`,
  };
}
