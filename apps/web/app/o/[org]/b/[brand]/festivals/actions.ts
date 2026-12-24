"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { eventProblem } from "@/lib/festivals";
import { type FieldLabels, type FormState, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/festivals`;
type Kind = "festival" | "holiday" | "travel_season" | "sale";
/** The form's own labels for the API's field names (bug t2-15). */
const LABELS: FieldLabels = { starts_on: "First day", ends_on: "Last day", lead_days: "Days ahead to plan", regions: "Where", note: "Note" };


function eventBody(form: FormData) {
  const starts = text(form, "starts_on");
  return {
    name: text(form, "name"),
    kind: (text(form, "kind") || "festival") as Kind,
    starts_on: starts,
    // Left empty: the API makes it one day, and an error about it never names a field the
    // person did not fill (bug t2-15).
    ends_on: text(form, "ends_on") || null,
    lead_days: Number(text(form, "lead_days") || "30"),
    regions: text(form, "regions")
      .split(",")
      .map((r) => r.trim())
      .filter(Boolean),
    note: text(form, "note") || null,
  };
}

export async function addStarter(org: string, brand: string, list: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/season-events/starter", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { list },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: result.data.added ? `Added ${result.data.added} dates. Check them and change any that differ for you.` : "You have these dates already." };
}

export async function addEvent(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const body = eventBody(form);
  const problem = eventProblem(body);
  if (problem) return { error: problem };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/season-events", {
    params: { path: { org_id: org, brand_id: brand } },
    body,
  });
  if (result.error) return problemState(result.error, undefined, LABELS);
  revalidatePath(root(org, brand));
  return { ok: `"${result.data.name}" added.` };
}

export async function changeEvent(org: string, brand: string, id: string, _prev: FormState, form: FormData): Promise<FormState> {
  const body = eventBody(form);
  const problem = eventProblem(body);
  if (problem) return { error: problem };
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/season-events/{event_id}", {
    params: { path: { org_id: org, brand_id: brand, event_id: id } },
    body,
  });
  if (result.error) return problemState(result.error, undefined, LABELS);
  revalidatePath(root(org, brand));
  return { ok: "Saved." };
}

export async function removeEvent(org: string, brand: string, id: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/season-events/{event_id}/remove", {
    params: { path: { org_id: org, brand_id: brand, event_id: id } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Removed." };
}

export async function restoreEvent(org: string, brand: string, id: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/season-events/{event_id}/restore", {
    params: { path: { org_id: org, brand_id: brand, event_id: id } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Restored." };
}
