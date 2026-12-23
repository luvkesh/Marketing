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
  // The file is checked after it is copied, and the check may find the library already has
  // the same file (from another free library, say): then say where it is, not "Saved".
  const same = await sameFileAs(client, org, brand, result.data.version.id);
  if (same) {
    return {
      ok: `Already in your Media library as "${same}", so it was not added again.${
        result.data.credit_required ? ` If you use it, put this credit with the post: ${result.data.credit}` : ""
      }`,
    };
  }
  return {
    ok: result.data.credit_required
      ? `Saved to your Media library. Put this credit with the post: ${result.data.credit}`
      : "Saved to your Media library. It is being checked like an upload.",
  };
}

type Client = Awaited<ReturnType<typeof api>>;

/** The title of the file already in the library that a new copy turned out to be, waiting a
 * few seconds for the copy's check; null when it is a new file (or still being checked). */
async function sameFileAs(client: Client, org: string, brand: string, versionId: string): Promise<string | null> {
  const get = (id: string) =>
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}", {
      params: { path: { org_id: org, brand_id: brand, version_id: id } },
    });
  for (let i = 0; i < 8; i++) {
    const found = (await get(versionId)).data;
    if (!found) return null;
    if (found.status === "duplicate") {
      if (!found.duplicate_of_id) return "an earlier file";
      const first = (await get(found.duplicate_of_id)).data;
      if (!first) return "an earlier file";
      const asset = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}", {
        params: { path: { org_id: org, brand_id: brand, asset_id: first.asset_id } },
      });
      return asset.data?.title ?? "an earlier file";
    }
    if (found.status !== "verifying" && found.status !== "awaiting_upload") return null;
    await new Promise((done) => setTimeout(done, 750));
  }
  return null;
}
