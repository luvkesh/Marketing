"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { formatsFrom, heldReason, platformSoundFrom, storyboardFrom } from "@/lib/video-maker";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/videos`;

function links(form: FormData) {
  return {
    presenter_id: text(form, "presenter_id") || null,
    product_version_id: text(form, "product_version_id") || null,
    music_version_id: text(form, "music_version_id") || null,
  };
}

function seconds(form: FormData): number {
  const n = Math.round(Number(text(form, "target_seconds")));
  return Number.isFinite(n) ? n : 0;
}

/** Saves a new plan; the API checks it and the project page shows what to fix. */
export async function createVideo(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const formats = formatsFrom(form);
  if (formats.length === 0) return { error: "Choose at least one size." };
  const client = await api(`${base(org, brand)}/new`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      title: text(form, "title"),
      target_seconds: seconds(form),
      formats,
      storyboard: storyboardFrom(form),
      ...links(form),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}/${result.data.id}`);
}

/** Asks the AI to plan a new video from the idea; the project page shows the plan when it is written. */
export async function planVideo(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const formats = formatsFrom(form);
  if (formats.length === 0) return { error: "Choose at least one size." };
  const client = await api(`${base(org, brand)}/new`);
  const pace = text(form, "pace");
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects/plan", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      title: text(form, "title"),
      idea: text(form, "idea"),
      target_seconds: seconds(form),
      formats,
      inception: text(form, "inception") === "direct" ? "direct" : "indirect",
      pace: pace === "slow" || pace === "fast" ? pace : "comfortable",
      hook_words: text(form, "hook_words") || null,
      ending_words: text(form, "ending_words") || null,
      language: text(form, "language") || "en-IN",
      voice: text(form, "voice") || null,
      voice_over: form.get("voice_over") === "on",
      platform_sound: platformSoundFrom(text(form, "platform_sound")),
      ...links(form),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  redirect(`${base(org, brand)}/${result.data.id}`);
}

/** Saves changes to a plan that is not being made. */
export async function updateVideo(
  org: string,
  brand: string,
  project: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const formats = formatsFrom(form);
  if (formats.length === 0) return { error: "Choose at least one size." };
  const client = await api(`${base(org, brand)}/${project}`);
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects/{project_id}", {
    params: { path: { org_id: org, brand_id: brand, project_id: project } },
    body: {
      title: text(form, "title"),
      target_seconds: seconds(form),
      formats,
      storyboard: storyboardFrom(form),
      ...links(form),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/${project}`);
  const blocks = result.data.findings.filter((f) => f.severity === "block").length;
  return { ok: blocks ? `Saved. ${blocks} thing${blocks === 1 ? "" : "s"} to fix before making it.` : "Saved. Ready to make." };
}

/** Starts making the video in every size it is planned for. */
export async function makeVideo(
  org: string,
  brand: string,
  project: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/${project}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects/{project_id}/make", {
    params: { path: { org_id: org, brand_id: brand, project_id: project } },
    body: {},
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/${project}`);
  return { ok: "Making it now. The page updates by itself." };
}

/** Cuts a made video to more sizes, from the clips it already has. */
export async function addSizes(
  org: string,
  brand: string,
  project: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const formats = formatsFrom(form);
  if (formats.length === 0) return { error: "Choose a size to add." };
  const client = await api(`${base(org, brand)}/${project}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects/{project_id}/sizes", {
    params: { path: { org_id: org, brand_id: brand, project_id: project } },
    body: { formats },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/${project}`);
  return { ok: "Cutting the new size from the same clips." };
}

/** Adds the brand's own model, from their photos, once a person confirms consent. */
export async function addOwnPerson(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const photos = form.getAll("photo_version_ids").map(String).filter(Boolean);
  if (photos.length === 0) return { error: "Choose at least one photo of the person." };
  if (photos.length > 5) return { error: "Choose at most 5 photos." };
  if (form.get("consent") !== "on") {
    return { error: "Tick the box to confirm this person agreed to appear in AI-made videos." };
  }
  const client = await api(`${base(org, brand)}/people`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/presenters", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      kind: "own_photos",
      name: text(form, "name"),
      photo_version_ids: photos,
      consent: true,
      description: text(form, "description") || null,
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/people`);
  return { ok: `${result.data.presenter.name} can now appear in your videos.` };
}

/** Has the AI make a new person (not a real one) from a description. */
export async function addAiPerson(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(`${base(org, brand)}/people`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/presenters", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { kind: "ai_made", name: text(form, "name"), description: text(form, "description"), seed: 0 },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/people`);
  return { ok: `${result.data.presenter.name} is made. Their picture appears once it is checked.` };
}

/** Stops using a person in new videos (videos made with them stay). */
export async function archivePerson(
  org: string,
  brand: string,
  presenter: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/people`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/presenters/{presenter_id}/archive", {
    params: { path: { org_id: org, brand_id: brand, presenter_id: presenter } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/people`);
  return { ok: "Removed from new videos." };
}

/** An upload ticket for the member's own voice recording (a WAV made in the page). */
export async function startRecordingUpload(
  org: string,
  brand: string,
  size: number,
): Promise<{ ok: true; versionId: string; url: string; fields: Record<string, string> } | { ok: false; error: string }> {
  const client = await api(`${base(org, brand)}/starring-you`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/starring-you/recording", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { filename: "my-voice.wav", size_bytes: size },
  });
  if (result.error) return { ok: false, error: problemState(result.error).error ?? "The recording could not be sent." };
  return { ok: true, versionId: result.data.version.id, url: result.data.upload.url, fields: result.data.upload.fields };
}

/** Puts the member in the brand's videos: their photos and their own voice, from the recording. */
export async function addStarringYou(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const recording = text(form, "recording_version_id");
  if (!recording) return { error: "Record your voice first." };
  const photos = form.getAll("photo_version_ids").map(String).filter(Boolean);
  if (photos.length === 0) return { error: "Choose at least one photo of you." };
  const client = await api(`${base(org, brand)}/starring-you`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/starring-you", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      name: text(form, "name"),
      photo_version_ids: photos,
      recording_version_id: recording,
      consent: form.get("consent") === "on",
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/starring-you`);
  revalidatePath(`${base(org, brand)}/people`);
  return { ok: "You are in your videos now. Pick yourself as the person in a new video." };
}

/** Deletes a person's face and voice for good (their own voice at the provider too). */
export async function erasePerson(
  org: string,
  brand: string,
  presenter: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/people`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/presenters/{presenter_id}/erase", {
    params: { path: { org_id: org, brand_id: brand, presenter_id: presenter } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/people`);
  revalidatePath(`${base(org, brand)}/starring-you`);
  return { ok: "Deleted: the photos, the recording and the copy of the voice are gone." };
}

/** A talking video a day from each script, starring the chosen person, as drafts (ADR-045). */
export async function planWeek(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const scripts = form
    .getAll("script")
    .map(String)
    .map((s) => s.trim())
    .filter(Boolean);
  if (scripts.length === 0) return { error: "Write at least one script." };
  const presenter = String(form.get("presenter_id") ?? "");
  if (!presenter) return { error: "Choose who is in the videos." };
  const formats = formatsFrom(form);
  if (formats.length === 0) return { error: "Choose at least one size." };
  const startOn = String(form.get("start_on") ?? "");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(startOn)) return { error: "Choose the first day." };
  const client = await api(`${base(org, brand)}/week`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects/week", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { scripts, presenter_id: presenter, formats, start_on: startOn, language: String(form.get("language") ?? "en-IN") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/week`);
  revalidatePath(base(org, brand));
  const n = result.data.length;
  return { ok: `${n} ${n === 1 ? "video is" : "videos are"} planned. Check them below, then make them.` };
}

/** Makes every planned video that no check stops; says which were held and why. */
export async function makeWeek(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const ids = form.getAll("project_id").map(String).filter(Boolean);
  if (ids.length === 0) return { error: "There is nothing planned to make." };
  const client = await api(`${base(org, brand)}/week`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects/week/make", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { project_ids: ids },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`${base(org, brand)}/week`);
  revalidatePath(base(org, brand));
  const { started, held } = result.data;
  if (held.length === 0) return { ok: `Making ${started.length} ${started.length === 1 ? "video" : "videos"} now.` };
  return {
    error: `${started.length} started. ${held.length} could not start: ${held.map((h) => heldReason(h.code)).join("; ")}. Open ${held.length === 1 ? "it" : "them"} below to see why.`,
  };
}
