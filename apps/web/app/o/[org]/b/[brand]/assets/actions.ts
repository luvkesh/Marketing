"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import {
  ASPECT_RATIOS,
  type ImageType,
  LICENCE_BASES,
  MAX_VARIATION,
  refusalWords,
  VIDEO_RATIOS,
  VIDEO_RESOLUTIONS,
  VIDEO_SECONDS,
  licenceMissing,
} from "@/lib/assets";
import { type FormState, csv, optional, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/assets`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export type AssetTicket =
  | { ok: true; assetId: string; versionId: string; url: string; fields: Record<string, string> }
  | { ok: false; error: string };

/** Starts an upload: a new asset, or the next version of ``assetId``. */
export async function startAssetUpload(
  org: string,
  brand: string,
  assetId: string | null,
  file: { title: string; kind: "image" | "logo" | "video"; filename: string; contentType: ImageType | "video/mp4"; size: number; tags: string[] },
): Promise<AssetTicket> {
  const client = await api(root(org, brand));
  const result = assetId
    ? await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}/versions", {
        params: { path: { ...path(org, brand), asset_id: assetId } },
        body: { filename: file.filename, content_type: file.contentType, size_bytes: file.size },
      })
    : await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path: path(org, brand) },
        body: {
          title: file.title,
          kind: file.kind,
          tags: file.tags,
          filename: file.filename,
          content_type: file.contentType,
          size_bytes: file.size,
        },
      });
  if (result.error) return { ok: false, error: problemState(result.error).error ?? "Upload refused." };
  return {
    ok: true,
    assetId: result.data.version.asset_id,
    versionId: result.data.version.id,
    url: result.data.upload.url,
    fields: result.data.upload.fields,
  };
}

export async function completeAssetUpload(org: string, brand: string, versionId: string): Promise<string | null> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}/complete", {
    params: { path: { ...path(org, brand), version_id: versionId } },
  });
  return result.error ? (problemState(result.error).error ?? "Could not finish the upload.") : null;
}

export async function assetVersionStatus(org: string, brand: string, versionId: string): Promise<string> {
  const client = await api(root(org, brand));
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}", {
    params: { path: { ...path(org, brand), version_id: versionId } },
  });
  return result.data?.status ?? "unknown";
}

/** Why the checks refused the version, in words; null when it was not refused or no reason is known. */
export async function assetVersionRefusal(org: string, brand: string, versionId: string): Promise<string | null> {
  const client = await api(root(org, brand));
  const result = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}", {
    params: { path: { ...path(org, brand), version_id: versionId } },
  });
  return result.data?.status === "rejected" ? refusalWords(result.data.status_reason) : null;
}

/**
 * The file never reached storage: the version waiting for it ends, and a new asset with
 * nothing else in it leaves the library, so no empty card stays. Best effort: a failure
 * here changes nothing the person sees (the next upload ends it).
 */
export async function cancelAssetUpload(org: string, brand: string, versionId: string): Promise<void> {
  const client = await api(root(org, brand));
  await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}/cancel", {
    params: { path: { ...path(org, brand), version_id: versionId } },
  });
}

export async function refreshAssets(org: string, brand: string): Promise<void> {
  revalidatePath(root(org, brand), "layout");
}

export async function generateImage(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const ratio = text(form, "aspect_ratio");
  const seed = Number(text(form, "seed") || "0");
  if (!(ASPECT_RATIOS as readonly string[]).includes(ratio)) return { error: "Choose a shape." };
  if (!Number.isInteger(seed) || seed < 0) return { error: "The variation is a whole number, 0 or more." };
  if (seed > MAX_VARIATION) return { error: `The variation is too large: use a number from 0 to ${MAX_VARIATION.toLocaleString("en-IN")}.` };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/generations", {
    params: { path: path(org, brand) },
    body: {
      title: text(form, "title"),
      tags: csv(form, "tags"),
      prompt: text(form, "prompt"),
      negative_prompt: optional(form, "negative_prompt"),
      aspect_ratio: ratio as (typeof ASPECT_RATIOS)[number],
      seed,
      output_format: text(form, "output_format") === "jpeg" ? "jpeg" : "png",
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return {
    ok: result.data.reused
      ? `Already made from the same request: "${result.data.asset.title}" was reused at no cost.`
      : `Made "${result.data.asset.title}". It is being checked like an upload.`,
  };
}

export async function generateVideo(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const ratio = text(form, "aspect_ratio");
  const seconds = Number.parseInt(text(form, "seconds"), 10);
  const resolution = text(form, "resolution");
  if (!(VIDEO_RATIOS as readonly string[]).includes(ratio)) return { error: "Choose a shape." };
  if (!(VIDEO_SECONDS as readonly number[]).includes(seconds)) return { error: "A video is 5 or 9 seconds." };
  if (!(VIDEO_RESOLUTIONS as readonly string[]).includes(resolution)) return { error: "Choose a size." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/videos", {
    params: { path: path(org, brand) },
    body: {
      title: text(form, "title"),
      tags: csv(form, "tags"),
      prompt: text(form, "prompt"),
      aspect_ratio: ratio as (typeof VIDEO_RATIOS)[number],
      seconds: seconds as (typeof VIDEO_SECONDS)[number],
      resolution: resolution as (typeof VIDEO_RESOLUTIONS)[number],
      loop: form.get("loop") === "on",
      start_version_id: optional(form, "start_version_id"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  if (result.data.version) return { ok: `Already made from the same request: "${result.data.asset.title}" was reused at no cost.` };
  return {
    ok: result.data.reused
      ? `"${result.data.asset.title}" is already being made from the same request.`
      : `Started "${result.data.asset.title}". A video takes a few minutes; it appears here once it is made and checked.`,
  };
}

export async function recordLicence(
  org: string,
  brand: string,
  asset: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const basis = text(form, "basis");
  if (!(LICENCE_BASES as readonly string[]).includes(basis)) return { error: "Choose how you have the right to use it." };
  const missing = licenceMissing(basis, optional(form, "licensor"), optional(form, "terms"));
  if (missing) return { error: missing };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}/licences", {
    params: { path: { ...path(org, brand), asset_id: asset } },
    body: {
      basis: basis as (typeof LICENCE_BASES)[number],
      licensor: optional(form, "licensor"),
      terms: optional(form, "terms"),
      scope: optional(form, "scope"),
      source_url: optional(form, "source_url"),
      reference: optional(form, "reference"),
      starts_on: optional(form, "starts_on"),
      expires_on: optional(form, "expires_on"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Right to use saved." };
}

export async function setAssetStatus(
  org: string,
  brand: string,
  asset: string,
  status: "active" | "archived",
  _prev: FormState,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}/status", {
    params: { path: { ...path(org, brand), asset_id: asset } },
    body: { status },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: status === "archived" ? "Archived." : "Restored." };
}

/** The version a file's bytes are kept in: itself, or the one the brand already had (a duplicate). */
export async function keptVersion(org: string, brand: string, versionId: string): Promise<{ assetId: string; versionId: string } | null> {
  const client = await api(root(org, brand));
  const get = (id: string) =>
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/asset-versions/{version_id}", {
      params: { path: { ...path(org, brand), version_id: id } },
    });
  let found = (await get(versionId)).data;
  if (found?.status === "duplicate" && found.duplicate_of_id) found = (await get(found.duplicate_of_id)).data;
  return found && found.status === "stored" ? { assetId: found.asset_id, versionId: found.id } : null;
}

/** An upload the person said is the business's own photo or logo: its right to use it. */
export async function markOwnUpload(org: string, brand: string, assetId: string): Promise<string | null> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}/licences", {
    params: { path: { ...path(org, brand), asset_id: assetId } },
    body: {
      basis: "owned",
      scope: "Uploaded to the Media library by a member who said it is the business's own.",
    },
  });
  if (result.error) return problemState(result.error).error ?? "Could not record that it is yours.";
  revalidatePath(root(org, brand), "layout");
  return null;
}
