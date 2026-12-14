"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { citationsFrom, GRADES, type Grade, MAX_CITATIONS, relevanceValue, retrievedAt } from "@/lib/research";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/research`;

export async function addReference(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const retrieved = retrievedAt(text(form, "retrieved_on"), new Date());
  if (!retrieved) return { error: "Enter the date you read it." };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      kind: "reference",
      title: text(form, "title"),
      url: optional(form, "url"),
      publisher: optional(form, "publisher"),
      retrieved_at: retrieved,
      excerpt: optional(form, "excerpt"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Source "${result.data.title}" added.` };
}

export async function addDocument(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const document = text(form, "document_id");
  if (!document) return { error: "Choose a document." };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { kind: "knowledge_document", document_id: document, excerpt: optional(form, "excerpt") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Source "${result.data.title}" added.` };
}

/** From Analytics: a stored KPI calculation becomes a source, ticked in the finding form. */
export async function citeCalculation(
  org: string,
  brand: string,
  calculation: string,
  _prev: FormState,
): Promise<FormState> {
  const client = await api(`/o/${org}/b/${brand}/analytics`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { kind: "metric_calculation", calculation_id: calculation },
  });
  if (result.error) return problemState(result.error);
  redirect(`${base(org, brand)}?cite=${result.data.id}#record-finding`);
}

export async function recordFinding(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const sources = citationsFrom(form);
  // The API refuses an unsourced finding too; this only saves a round trip.
  if (sources.length === 0) return { error: "Choose at least one source. A finding cannot be saved without one." };
  if (sources.length > MAX_CITATIONS) return { error: `A finding can cite at most ${MAX_CITATIONS} sources.` };
  const relevance = relevanceValue(text(form, "relevance"));
  if (relevance === null) return { error: "Relevance is a percentage from 0 to 100." };
  const grade = text(form, "evidence_grade");
  if (!(GRADES as readonly string[]).includes(grade)) return { error: "Choose an evidence grade." };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/findings", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      topic: text(form, "topic"),
      summary: text(form, "summary"),
      evidence_grade: grade as Grade,
      relevance,
      sources,
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: `Finding recorded under "${result.data.topic}".` };
}

export async function archiveFinding(
  org: string,
  brand: string,
  finding: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/findings/{finding_id}/archive", {
    params: { path: { org_id: org, brand_id: brand, finding_id: finding } },
    body: { reason: text(form, "reason") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Finding archived." };
}

export async function capturePage(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/captures", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { url: text(form, "url") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Reading the page. It appears below when it is done." };
}
