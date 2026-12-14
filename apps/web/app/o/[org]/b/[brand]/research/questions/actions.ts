"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { chosenSources, MAX_SOURCES } from "@/lib/research-questions";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/research`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

export async function askQuestion(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const question = text(form, "question").trim();
  if (question.length < 3) return { error: "Write the question." };
  const sources = chosenSources(form);
  if (sources && sources.length > MAX_SOURCES) return { error: `Choose at most ${MAX_SOURCES} sources.` };
  const client = await api(`${base(org, brand)}/questions`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/questions", {
    params: { path: path(org, brand) },
    body: { question, source_ids: sources, agent: "d2.market_researcher" },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: "Asked. The answer appears below when the research agent has read the sources." };
}

export async function decideProposal(
  org: string,
  brand: string,
  question: string,
  index: number,
  accept: boolean,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(`${base(org, brand)}/questions/${question}`);
  const params = { path: { ...path(org, brand), question_id: question, index } };
  const result = accept
    ? await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/questions/{question_id}/proposals/{index}/accept", {
        params,
      })
    : await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/questions/{question_id}/proposals/{index}/reject", {
        params,
        body: { note: optional(form, "note") },
      });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand), "layout");
  return { ok: accept ? "Accepted: the finding is recorded in your name." : "Rejected." };
}
