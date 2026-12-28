"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { type FormState, problemState } from "@/lib/form";
import { giveawayFromForm } from "@/lib/giveaways";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/giveaways`;

const PROBLEMS = {
  unknown_post: "Choose one of your published Instagram or Facebook posts.",
  mentions_not_allowed: "Facebook does not allow asking people to tag friends. Set tags to none.",
  entries_still_open: "Entries are still open. The draw can run once they close.",
  comments_not_read:
    "The post's comments have not been read since entries closed. Read the account again on Connected accounts, then draw.",
} as const;

function problem(error: unknown): FormState {
  const code = (error as { code?: string } | undefined)?.code;
  if (code && code in PROBLEMS) return { error: PROBLEMS[code as keyof typeof PROBLEMS] };
  return problemState(error);
}

/** Opens a giveaway: its rules and the fingerprint of the draw's secret are fixed from now. */
export async function openGiveaway(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const parsed = giveawayFromForm(form, await brandTimeZone(org, brand));
  if ("error" in parsed) return { error: parsed.error };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/giveaways", {
    params: { path: { org_id: org, brand_id: brand } },
    body: parsed.body,
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.id}?opened=1`);
}

/** Freezes the entries, shows the secret and picks the winners. Once only. */
export async function drawGiveaway(org: string, brand: string, id: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${id}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/giveaways/{giveaway_id}/draw", {
    params: { path: { org_id: org, brand_id: brand, giveaway_id: id } },
  });
  if (result.error) return problem(result.error);
  revalidatePath(`${root(org, brand)}/${id}`);
  revalidatePath(root(org, brand));
  return { ok: `Drawn from ${result.data.entries} entries. Contact each winner, then confirm them here.` };
}

/** Confirms a winner, or sets them aside with the reason, which draws the next one. */
export async function decidePick(
  org: string,
  brand: string,
  id: string,
  pick: string,
  confirm: boolean,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const reason = String(form.get("reason") ?? "").trim();
  if (!confirm && !reason) return { error: "Say why, for example “did not reply within 7 days”. It is shown on the public record." };
  const client = await api(`${root(org, brand)}/${id}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/giveaways/{giveaway_id}/picks/{pick_id}", {
    params: { path: { org_id: org, brand_id: brand, giveaway_id: id, pick_id: pick } },
    body: { confirm, reason: confirm ? null : reason },
  });
  if (result.error) return problem(result.error);
  revalidatePath(`${root(org, brand)}/${id}`);
  return { ok: confirm ? "Confirmed as a winner." : "Set aside. The next winner was drawn from the same secret." };
}

/** Calls the giveaway off before the draw. The reason is shown on the public record. */
export async function cancelGiveaway(org: string, brand: string, id: string, _prev: FormState, form: FormData): Promise<FormState> {
  const reason = String(form.get("reason") ?? "").trim();
  if (!reason) return { error: "Say why. It is shown on the public record." };
  const client = await api(`${root(org, brand)}/${id}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/giveaways/{giveaway_id}/cancel", {
    params: { path: { org_id: org, brand_id: brand, giveaway_id: id } },
    body: { reason },
  });
  if (result.error) return problem(result.error);
  revalidatePath(`${root(org, brand)}/${id}`);
  revalidatePath(root(org, brand));
  return { ok: "Called off. The public record says so." };
}
