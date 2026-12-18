"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, csv, optional, problemState, text } from "@/lib/form";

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
    return { error: result.data.snapshot.reason ?? "It could not be read." };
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

/** Adds a competitor with its websites (only pages on them can be watched). */
export async function addCompetitor(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const name = text(form, "name");
  if (!name) return { error: "Enter the competitor's name." };
  const domains = csv(form, "domains").map((d) =>
    d.replace(/^https?:\/\//, "").replace(/\/.*$/, "").toLowerCase(),
  );
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors", {
    params: { path: path(org, brand) },
    body: { name, domains, social_handles: {}, notes: null },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Competitor added." };
}
