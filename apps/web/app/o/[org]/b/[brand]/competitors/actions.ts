"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, csv, optional, problemState, text } from "@/lib/form";
import { domainOf, readingProblem } from "@/lib/competitors";
import { instagramHandleOf } from "@/lib/onboarding";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/competitors`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

type Kind = "page" | "instagram" | "ad_link";
const KINDS: readonly Kind[] = ["page", "instagram", "ad_link"];

/** Starts watching a competitor's page, Instagram account or a pasted ad. */
export async function addWatch(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const competitor = text(form, "competitor_id");
  const kind = text(form, "kind") as Kind;
  const target = text(form, "target");
  if (!competitor) return { error: "Choose a competitor." };
  if (!KINDS.includes(kind)) return { error: "Choose what to watch." };
  if (!target) return { error: "Enter the link or username." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/competitor-watches", {
    params: { path: path(org, brand) },
    body: {
      competitor_id: competitor,
      kind,
      target,
      label: optional(form, "label"),
      realm: form.get("demo") === "on" ? "demo" : "live",
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: kind === "ad_link" ? "Ad saved." : "Watching it. Press Check now to read it." };
}

/** Reads a watch now (a live page is read in the background; check again to see it). */
export async function checkNow(
  org: string,
  brand: string,
  watch: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/competitor-watches/{watch_id}/check",
    { params: { path: { ...path(org, brand), watch_id: watch } } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  const found = result.data.changes.length;
  if (result.data.snapshot.status === "reading") {
    return { ok: "Reading the page. Check again in a few minutes." };
  }
  if (result.data.snapshot.status === "failed") {
    return { error: `It could not be read. ${readingProblem(result.data.snapshot.reason)}` };
  }
  return { ok: found ? `${found} change${found === 1 ? "" : "s"} found.` : "No changes." };
}

/** Pauses or resumes a watch. */
export async function setWatchStatus(
  org: string,
  brand: string,
  watch: string,
  status: "active" | "paused",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.PATCH(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/competitor-watches/{watch_id}",
    { params: { path: { ...path(org, brand), watch_id: watch } }, body: { status } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: status === "paused" ? "Paused." : "Watching again." };
}

/** Keeps or dismisses a change. */
export async function decideChange(
  org: string,
  brand: string,
  change: string,
  status: "kept" | "dismissed",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/competitor-changes/{change_id}/decision",
    { params: { path: { ...path(org, brand), change_id: change } }, body: { status } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: status === "kept" ? "Kept." : "Dismissed." };
}

/** The competitor as typed: its name and websites (each as its domain), or why not. */
function competitorFrom(form: FormData): { name: string; domains: string[] } | { error: string } {
  const name = text(form, "name");
  if (!name) return { error: "Enter the competitor's name." };
  if (name.length > 200) return { error: "Keep the name to 200 characters." };
  const domains = csv(form, "domains").map(domainOf);
  const bad = domains.find((d) => !DOMAIN.test(d));
  if (bad) return { error: `“${bad}” is not a website. Write it as a domain, such as example.com.` };
  return { name, domains };
}

/** A domain as people type it: labels of letters, digits and hyphens, with a dot. */
const DOMAIN = /^(?!-)[a-z0-9-]{1,63}(\.(?!-)[a-z0-9-]{1,63})+$/;

/** Adds a competitor with its websites (only pages on them can be watched). */
export async function addCompetitor(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const typed = competitorFrom(form);
  if ("error" in typed) return typed;
  const { name, domains } = typed;
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors", {
    params: { path: path(org, brand) },
    body: { name, domains, social_handles: {}, notes: null },
  });
  if (result.error) return result.response.status === 409 ? { error: sameName(name) } : problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Competitor added." };
}

/** A competitor's name is used once per brand (the API's 409). */
function sameName(name: string): string {
  return `You already watch a competitor called ${name}.`;
}

/** Changes a competitor's name and websites (its watches stay). */
export async function changeCompetitor(
  org: string,
  brand: string,
  competitor: string,
  keep: { social_handles: Record<string, string>; notes: string | null },
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const typed = competitorFrom(form);
  if ("error" in typed) return typed;
  // The Instagram username and notes are changed here too when the form has them; other handles are kept.
  const social_handles = { ...keep.social_handles };
  if (form.has("instagram")) {
    const raw = text(form, "instagram");
    const handle = raw ? instagramHandleOf(raw) : null;
    if (raw && !handle) return { error: "Write the Instagram username, such as @example." };
    if (handle) social_handles.instagram = handle;
    else delete social_handles.instagram;
  }
  const notes = form.has("notes") ? optional(form, "notes") : keep.notes;
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors/{competitor_id}", {
    params: { path: { ...path(org, brand), competitor_id: competitor } },
    body: { ...typed, social_handles, notes },
  });
  if (result.error) return result.response.status === 409 ? { error: sameName(typed.name) } : problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved." };
}

/** Removes a competitor. */
export async function removeCompetitor(
  org: string,
  brand: string,
  competitor: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors/{competitor_id}", {
    params: { path: { ...path(org, brand), competitor_id: competitor } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Removed." };
}
