"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { hoursFrom } from "@/lib/booking";
import { stageInfo } from "@/lib/lead-hunter";
import { count } from "@/lib/numbers";
import { withOffset } from "@/lib/publishing";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/leads`;

/** Read what came in since the last look and keep the people who showed a buying signal. Reads only. */
export async function findLeads(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/lead-hunter/hunts", {
    params: { path: { org_id: org, brand_id: brand } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  const { found, updated, read } = result.data;
  if (read === 0) return { ok: "Nothing new since the last look." };
  if (found === 0 && updated === 0) return { ok: `Read ${count(read)} new messages and sign-ups. No buying signs this time.` };
  return { ok: `${count(found)} new ${found === 1 ? "lead" : "leads"}, ${count(updated)} already known updated.` };
}

/** A person's check on one lead: what they need, when, whether the budget fits, the stage and a note. */
export async function checkLead(
  org: string,
  brand: string,
  leadId: string,
  timeZone: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const stage = text(form, "stage");
  const local = text(form, "follow_up_local");
  const followUpAt = local ? withOffset(local, timeZone) : null;
  if (local && !followUpAt) return { error: "Pick a day and a time to follow up, or leave it empty." };
  const followUpNote = text(form, "follow_up_note") || null;
  if (followUpNote && !followUpAt) return { error: "Pick when to follow up, so the note has a time." };
  const body = {
    need: text(form, "need") || null,
    timing: (text(form, "timing") || "unknown") as "now" | "this_month" | "later" | "unknown",
    budget: (text(form, "budget") || "unknown") as "fits" | "too_low" | "unknown",
    note: text(form, "note") || null,
    follow_up_at: followUpAt,
    follow_up_note: followUpNote,
    ...(stage ? { stage: stage as "auto" | "watching" | "checking" | "ready" | "won" | "lost" } : {}),
  };
  const client = await api(root(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/lead-hunter/leads/{lead_id}", {
    params: { path: { org_id: org, brand_id: brand, lead_id: leadId } },
    body,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved." };
}

/** A person adds this contact as a lead (asked in the shop, by phone). Someone already a lead stays one lead. */
export async function addToLeadHunter(org: string, brand: string, contactId: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/lead-hunter/leads", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { contact_id: contactId },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: `In Lead Hunter as ${stageInfo(result.data.stage).label.toLowerCase()}.` };
}

/** When the business takes calls: on or off, the call, and one span of hours a day. */
export async function saveBookingTimes(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const read = hoursFrom((name) => text(form, name));
  if ("error" in read) return { error: read.error };
  const call = Number(text(form, "call_minutes"));
  const gap = Number(text(form, "gap_minutes"));
  const body = {
    taking: form.get("taking") === "on",
    title: text(form, "title"),
    where: text(form, "where"),
    call_minutes: call as 15 | 20 | 30 | 45 | 60,
    gap_minutes: gap as 0 | 5 | 10 | 15 | 30,
    days_ahead: Number(text(form, "days_ahead")),
    notice_hours: Number(text(form, "notice_hours")),
    hours: read.hours,
  };
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/lead-hunter/booking-times", {
    params: { path: { org_id: org, brand_id: brand } },
    body,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: body.taking ? "Saved. Leads can book calls now." : "Saved. Call booking is off." };
}
