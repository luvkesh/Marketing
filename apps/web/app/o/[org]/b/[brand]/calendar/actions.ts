"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { entryFields, type EntryStatus } from "@/lib/calendar";
import { pastNote } from "@/lib/calendar-past";
import { dayLabel } from "@/lib/periods";
import { type FormState, optional, problemState, text } from "@/lib/form";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/calendar`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function planEntry(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const status = text(form, "status") === "idea" ? "idea" : "planned";
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
    params: { path: path(org, brand) },
    body: { ...entryFields(form), status, note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: `"${result.data.topic}" ${status === "idea" ? "added as an idea" : "planned"}.${pastNote(result.data)}` };
}

export async function editEntry(
  org: string,
  brand: string,
  entry: string,
  version: number,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/${entry}`);
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}", {
    params: { path: { ...path(org, brand), entry_id: entry } },
    body: { ...entryFields(form), version, reason: text(form, "reason") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return {
    ok: result.data.version === version ? "Nothing changed." : `Saved as version ${result.data.version}.${pastNote(result.data)}`,
  };
}

/** Moves an entry to another day at the same time (dragged on the month view). The reason is
 * kept in the entry's history like any other change; the API checks the day against the
 * campaign's dates and the entry's version. */
export async function rescheduleEntry(
  org: string,
  brand: string,
  entry: string,
  version: number,
  plannedLocal: string,
): Promise<FormState> {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(plannedLocal)) return { error: "That day could not be read." };
  const client = await api(base(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}", {
    params: { path: { ...path(org, brand), entry_id: entry } },
    body: { version, planned_local: plannedLocal, reason: "Moved on the calendar" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: `"${result.data.topic}" moved to ${dayLabel(plannedLocal.slice(0, 10))}.${pastNote(result.data)}` };
}

const MOVED: Record<EntryStatus, string> = {
  idea: "Moved to ideas.",
  planned: "Planned.",
  in_production: "In production.",
  ready: "Ready.",
  cancelled: "Cancelled.",
};

export async function moveEntry(
  org: string,
  brand: string,
  entry: string,
  version: number,
  to: EntryStatus,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries/{entry_id}/status", {
    params: { path: { ...path(org, brand), entry_id: entry } },
    body: { version, status: to, reason: optional(form, "reason") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: MOVED[to] };
}

export async function decideProposal(
  org: string,
  brand: string,
  entry: string,
  proposal: string,
  accept: boolean,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/${entry}`);
  const route = accept
    ? "/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-proposals/{proposal_id}/accept"
    : "/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-proposals/{proposal_id}/reject";
  const result = await client.POST(route, {
    params: { path: { ...path(org, brand), proposal_id: proposal } },
    body: { note: optional(form, "note") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: accept ? "Accepted: the change is made in your name." : "Rejected." };
}
