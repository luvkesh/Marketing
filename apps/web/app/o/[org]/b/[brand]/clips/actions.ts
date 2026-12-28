"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/clips`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export type ClipTicket =
  | { ok: true; sourceId: string; url: string; fields: Record<string, string> }
  | { ok: false; error: string };

export interface ClipChoices {
  title: string;
  filename: string;
  size: number;
  rights: boolean;
  language: string;
  clipLength: "short" | "medium" | "long";
  clipCount: number;
  frame: "fill" | "fit";
  captions: boolean;
}

/** Records the long video and the person's tick on the rights, and gives the upload ticket. */
export async function startClipSource(org: string, brand: string, choices: ClipChoices): Promise<ClipTicket> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/clip-sources", {
    params: { path: path(org, brand) },
    body: {
      title: choices.title,
      filename: choices.filename,
      size_bytes: choices.size,
      rights: choices.rights,
      language: choices.language,
      clip_length: choices.clipLength,
      clip_count: choices.clipCount,
      frame: choices.frame,
      captions: choices.captions,
    },
  });
  if (result.error) return { ok: false, error: problemState(result.error).error ?? "The video was refused." };
  return { ok: true, sourceId: result.data.source.id, url: result.data.upload.url, fields: result.data.upload.fields };
}

/** The file is in storage: checking, hearing, finding and cutting start. */
export async function clipSourceUploaded(org: string, brand: string, sourceId: string): Promise<string | null> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/clip-sources/{source_id}/uploaded", {
    params: { path: { ...path(org, brand), source_id: sourceId } },
  });
  revalidatePath(root(org, brand));
  return result.error ? (problemState(result.error).error ?? "The video did not arrive.") : null;
}

/** Tries a stopped video again from the step it stopped at. */
export async function retryClipSource(org: string, brand: string, sourceId: string, _prev: FormState): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${sourceId}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/clip-sources/{source_id}/retry", {
    params: { path: { ...path(org, brand), source_id: sourceId } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${root(org, brand)}/${sourceId}`);
  return { ok: "Trying again." };
}

type ClipChange = { hook?: string; frame?: "fill" | "fit"; drop?: boolean; focus?: number };

async function change(org: string, brand: string, sourceId: string, clipId: string, body: ClipChange): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${sourceId}`);
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/clips/{clip_id}", {
    params: { path: { ...path(org, brand), clip_id: clipId } },
    body,
  });
  if (result.error) return problemState(result.error, undefined, { hook: "Opening line" });
  revalidatePath(`${root(org, brand)}/${sourceId}`);
  return { ok: body.drop === undefined ? "Saved. The clip is being cut again." : body.drop ? "Dropped." : "Back in the list." };
}

/** A new opening line (the clip is cut again with it). */
export async function changeClipHook(org: string, brand: string, sourceId: string, clipId: string, _prev: FormState, form: FormData) {
  return change(org, brand, sourceId, clipId, { hook: text(form, "hook") });
}

/** Whole picture on a soft backdrop (fit) or filled to the edges (fill). */
export async function changeClipFrame(org: string, brand: string, sourceId: string, clipId: string, _prev: FormState, form: FormData) {
  return change(org, brand, sourceId, clipId, { frame: text(form, "frame") === "fit" ? "fit" : "fill" });
}

export async function dropClip(org: string, brand: string, sourceId: string, clipId: string, drop: boolean, _prev: FormState) {
  return change(org, brand, sourceId, clipId, { drop });
}
