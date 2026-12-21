"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { STOCK_KINDS, type StockKind } from "@/lib/stock";

/** Copies a chosen photo, video or sound into the Media library, with its licence and credit. */
export async function keepStock(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const kind = text(form, "kind");
  if (!(STOCK_KINDS as readonly string[]).includes(kind)) return { error: "Choose a photo, video or sound." };
  const client = await api(`/o/${org}/b/${brand}/assets/stock`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/stock/imports", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { source: text(form, "source"), kind: kind as StockKind, id: text(form, "id"), tags: [] },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}/assets`, "layout");
  if (result.data.reused) return { ok: "Already in your Media library." };
  return {
    ok: result.data.credit_required
      ? `Saved to your Media library. Put this credit with the post: ${result.data.credit}`
      : "Saved to your Media library. It is being checked like an upload.",
  };
}
