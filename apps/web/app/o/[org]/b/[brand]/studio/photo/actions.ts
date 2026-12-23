"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { problemState } from "@/lib/form";
import { type Look, type Shape, capMinor, placeOf, videoPrompt } from "@/lib/photo-shoot";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/studio/photo`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

/** Records that the photo is the business's own, so content may show it. */
export async function ownPhoto(org: string, brand: string, assetId: string): Promise<string | null> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}/licences", {
    params: { path: { ...path(org, brand), asset_id: assetId } },
    body: { basis: "owned", terms: "Our own photo, taken for our marketing." },
  });
  return result.error ? (problemState(result.error).error ?? "Could not save that the photo is yours.") : null;
}

export type PictureResult =
  | { ok: true; assetId: string; versionId: string; title: string; reused: boolean; costNanos: number; currency: string }
  | { ok: false; error: string };

export async function makePicture(
  org: string,
  brand: string,
  request: { sourceVersionId: string; look: Look["key"]; shape: Shape; colour: string | null; title?: string },
): Promise<PictureResult> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/photo-shoots", {
    params: { path: path(org, brand) },
    body: {
      source_version_id: request.sourceVersionId,
      look: request.look,
      shape: request.shape,
      colour: request.look === "colour" ? request.colour : null,
      seed: 0,
      tags: [],
      // "Tea flask · Clean white": the name the person typed, not an earlier upload's.
      title: request.title?.slice(0, 200) || undefined,
    },
  });
  if (result.error) {
    // The same code means Google's own limit on the Google listing page (lib/form.ts).
    const code = (result.error as { code?: string }).code;
    if (code === "photo_too_small") return { ok: false, error: "This photo is too small. Use a larger one." };
    return { ok: false, error: problemState(result.error).error ?? "That did not work. Try again." };
  }
  revalidatePath(`/o/${org}/b/${brand}/assets`, "layout");
  return {
    ok: true,
    assetId: result.data.asset.id,
    versionId: result.data.version.id,
    title: result.data.asset.title,
    reused: result.data.reused,
    costNanos: result.data.cost_nanos,
    currency: result.data.currency,
  };
}

export type PostResult = { ok: true; briefId: string | null } | { ok: false; error: string };

/** Plans a post for the picture: your AI team writes the caption once the plan is approved. */
export async function planPost(
  org: string,
  brand: string,
  request: { versionId: string; about: string; say: string; place: string; objectiveId: string },
): Promise<PostResult> {
  const place = placeOf(request.place);
  if (!place) return { ok: false, error: "Choose where the post goes." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/photo-posts", {
    params: { path: path(org, brand) },
    body: {
      asset_version_id: request.versionId,
      about: request.about,
      say: request.say.trim() || null,
      channel: place.channel,
      format: place.format,
      objective_id: request.objectiveId,
    },
  });
  if (result.error) return { ok: false, error: problemState(result.error).error ?? "That did not work. Try again." };
  revalidatePath(`/o/${org}/b/${brand}/studio`, "layout");
  return { ok: true, briefId: result.data.brief_id };
}

export type VideoResult = { ok: true; reused: boolean } | { ok: false; error: string };

/** Asks for a short upright video that starts from the picture, for no more than the price shown. */
export async function makeVideo(
  org: string,
  brand: string,
  request: { versionId: string; about: string; costNanos: number },
): Promise<VideoResult> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/videos", {
    params: { path: path(org, brand) },
    body: {
      title: `${request.about} · Short video`.slice(0, 200),
      tags: ["studio-video"],
      prompt: videoPrompt(request.about),
      aspect_ratio: "9:16",
      seconds: 5,
      resolution: "720p",
      loop: false,
      start_version_id: request.versionId,
      max_cost_minor: capMinor(request.costNanos),
    },
  });
  if (result.error) return { ok: false, error: problemState(result.error).error ?? "That did not work. Try again." };
  revalidatePath(`/o/${org}/b/${brand}/assets`, "layout");
  return { ok: true, reused: result.data.reused || Boolean(result.data.version) };
}
