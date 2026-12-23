"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, csv, problemState, text } from "@/lib/form";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/ai-search`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

/** Adds a question customers ask an AI assistant. */
export async function addQuestion(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const question = text(form, "text");
  if (question.length < 5) return { error: "Write the question a customer would ask." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ai-search-questions", {
    params: { path: path(org, brand) },
    body: { text: question },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Question added. Every check from now on asks it." };
}

/** Pauses a question or asks it again. */
export async function setQuestionStatus(
  org: string,
  brand: string,
  question: string,
  status: "active" | "paused",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.PATCH(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/ai-search-questions/{question_id}",
    { params: { path: { ...path(org, brand), question_id: question } }, body: { status } },
  );
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: status === "paused" ? "Paused." : "It is asked again." };
}

/** Asks every question now: the real assistants, or the test ones. */
export async function startCheck(
  org: string,
  brand: string,
  realm: "live" | "demo",
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ai-search-checks", {
    params: { path: path(org, brand) },
    body: { realm },
  });
  if (result.error) {
    const code = (result.error as { code?: string }).code;
    if (code === "no_assistant_reachable") {
      return { error: "No AI assistant is connected yet. Try it with test data meanwhile." };
    }
    if (code === "no_questions") return { error: "Add a question first." };
    if (code === "checked_today") return { error: "Today's check is done. You can check again tomorrow." };
    return problemState(result.error);
  }
  revalidatePath(root(org, brand));
  return {
    ok:
      result.data.status === "running"
        ? "Asking the assistants. Answers arrive over the next minutes."
        : "Done. The answers are below.",
  };
}

/** Schedules the check for every Monday morning. It shows on Scheduled tasks, where it can be changed. */
export async function checkWeekly(
  org: string,
  brand: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  // A weekly check with no assistant to ask would never get an answer.
  const assistants = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ai-search/assistants", {
    params: { path: path(org, brand), query: { realm: "live" } },
  });
  if (assistants.error) return problemState(assistants.error);
  if (!assistants.data.some((a) => a.available)) {
    return { error: "No AI assistant is connected yet, so there is nothing to check each week." };
  }
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/scheduled-tasks", {
    params: { path: path(org, brand) },
    body: { kind: "ai_search_check", cadence: "weekly", weekday: 1, time_of_day: "09:00", params: {} },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Scheduled for every Monday at 09:00." };
}

/** Saves the names and websites that count as the business, and the country asked for. */
export async function saveProfile(
  org: string,
  brand: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/ai-search/profile", {
    params: { path: path(org, brand) },
    body: {
      names: csv(form, "names"),
      domains: csv(form, "domains"),
      country: text(form, "country").toUpperCase() || "IN",
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved. The next check uses it." };
}
