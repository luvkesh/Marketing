"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { KEYWORD_ANALYST } from "@/lib/research-questions";

const REALMS = ["live", "demo"] as const;
const base = (org: string, brand: string) => `/o/${org}/b/${brand}/research/search-queries`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function addTerm(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const term = text(form, "term");
  if (term.length < 2) return { error: "Write the search term." };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/search-terms", {
    params: { path: path(org, brand) },
    body: { term },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: `Search term "${result.data.term}" added.` };
}

export async function removeTerm(org: string, brand: string, term: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/search-terms/{term_id}/archive", {
    params: { path: { ...path(org, brand), term_id: term } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: `Search term "${result.data.term}" removed.` };
}

export async function makeReport(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const realm = text(form, "realm");
  const start = text(form, "period_start");
  const end = text(form, "period_end");
  if (!start || !end) return { error: "Choose the first and the last day." };
  // ISO dates compare as text.
  if (end < start) return { error: "The last day is before the first day." };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/measurement/search-query-reports", {
    params: { path: path(org, brand) },
    body: {
      period_start: start,
      period_end: end,
      realm: REALMS.find((r) => r === realm) ?? "live",
      data_source_id: optional(form, "data_source_id"),
    },
  });
  if (result.error) return problemState(result.error);
  redirect(`${base(org, brand)}/${result.data.id}`);
}

export async function citeReport(org: string, brand: string, report: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(`${base(org, brand)}/${report}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/sources", {
    params: { path: path(org, brand) },
    body: { kind: "search_query_report", report_id: report },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(`/o/${org}/b/${brand}/research`, "layout");
  return { ok: `Cited in research as "${result.data.title}".` };
}

export async function askKeywordAnalyst(
  org: string,
  brand: string,
  source: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const question = text(form, "question");
  if (question.length < 3) return { error: "Write the question." };
  const client = await api(`/o/${org}/b/${brand}/research/questions`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/questions", {
    params: { path: path(org, brand) },
    body: { question, source_ids: [source], agent: KEYWORD_ANALYST },
  });
  if (result.error) return problemState(result.error);
  redirect(`/o/${org}/b/${brand}/research/questions/${result.data.id}`);
}
