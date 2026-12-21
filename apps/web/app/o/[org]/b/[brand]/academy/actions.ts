"use server";

import { revalidatePath } from "next/cache";

import { api, data } from "@/lib/api";

/** Marks a lesson (its id) or an explainer (`video:<id>`) finished for this person, or not. */
export async function setFinished(org: string, brand: string, item: string, finished: boolean): Promise<void> {
  const root = `/o/${org}/b/${brand}/academy`;
  const client = await api(root);
  const params = { path: { org_id: org, brand_id: brand, item } };
  const path = "/api/v1/orgs/{org_id}/brands/{brand_id}/academy/finished/{item}" as const;
  if (finished) data(await client.PUT(path, { params }), root);
  else {
    const result = await client.DELETE(path, { params });
    if (!result.response.ok) data(result, root);
  }
  revalidatePath(root, "layout");
}
