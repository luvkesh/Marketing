"use server";

import { api } from "@/lib/api";
import { problemState } from "@/lib/form";
import type { PromptPurpose, Refined } from "@/lib/prompt-box";

const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });
const here = (org: string, brand: string) => `/o/${org}/b/${brand}`;

/** Whether Refine can be pressed: the prompt writer is switched on once it passed its tests. */
export async function refineReady(org: string, brand: string): Promise<boolean> {
  const client = await api(here(org, brand));
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/prompt-writer", {
    params: { path: path(org, brand) },
  });
  return result.data?.ready ?? false;
}

/** Asks the prompt writer to rewrite the words; the text box then follows it with refineCheck. */
export async function refineAsk(
  org: string,
  brand: string,
  ask: { purpose: PromptPurpose; text: string; links: string[]; pictures: number; videos: number; maxLength: number },
): Promise<Refined> {
  const client = await api(here(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/prompt-refinements", {
    params: { path: path(org, brand) },
    body: {
      purpose: ask.purpose,
      text: ask.text,
      links: ask.links.slice(0, 10),
      pictures: Math.min(ask.pictures, 20),
      videos: Math.min(ask.videos, 20),
      max_length: Math.max(20, Math.min(ask.maxLength, 4000)),
    },
  });
  if (result.error) return { state: "failed", error: problemState(result.error).error ?? "That did not work." };
  return { state: "working", id: result.data.id };
}

export async function refineCheck(org: string, brand: string, id: string): Promise<Refined> {
  const client = await api(here(org, brand));
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/prompt-refinements/{refinement_id}", {
    params: { path: { ...path(org, brand), refinement_id: id } },
  });
  if (result.error) return { state: "failed", error: problemState(result.error).error ?? "That did not work." };
  const r = result.data;
  if (r.status === "done" && r.prompt) return { state: "done", prompt: r.prompt, said: r.said ?? "" };
  if (r.status === "failed") return { state: "failed", error: r.reason ?? "Your AI team could not refine it this time." };
  return { state: "working", id: r.id };
}
