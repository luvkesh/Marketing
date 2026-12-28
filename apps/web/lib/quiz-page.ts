import "server-only";

import { createPublicApiClient } from "@mos/api-client";
import { cache } from "react";

import { config } from "./config";
import { isPayToken } from "./payment-links";
import type { PublicQuiz, QuizResult } from "./quizzes";

/**
 * A quiz's public page (Quiz Hook). The people who open it have no account here: the signed
 * token in the address names the quiz, and the token of one finished quiz lets them leave
 * their details for that one only.
 */
const client = () => createPublicApiClient(config().apiUrl);

/** What the page shows; null when the quiz is not ours or not on its page. Read once per request. */
export const readQuiz = cache(async function readQuiz(token: string): Promise<PublicQuiz | null> {
  if (!isPayToken(token)) return null;
  const result = await client().GET("/api/v1/pay/quiz/{token}", { params: { path: { token } }, cache: "no-store" });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The quiz could not be read (${result.response.status})`);
});

/** One finished quiz's result; null when the answer is not this quiz's. */
export async function readResult(token: string, answer: string): Promise<QuizResult | null> {
  if (!isPayToken(token) || !isPayToken(answer)) return null;
  const result = await client().GET("/api/v1/pay/quiz/{token}/answers/{answer_token}", {
    params: { path: { token, answer_token: answer } },
    cache: "no-store",
  });
  if (result.data) return result.data;
  if (result.response.status === 404 || result.response.status === 422) return null;
  throw new Error(`The result could not be read (${result.response.status})`);
}

export type Sent<T> = { data: T } | { error: unknown };

export async function sendAnswers(token: string, answers: string[]): Promise<Sent<{ answer_token: string }>> {
  const result = await client().POST("/api/v1/pay/quiz/{token}/answers", {
    params: { path: { token } },
    body: { answers },
    cache: "no-store",
  });
  return result.data ? { data: result.data } : { error: result.error };
}

export async function sendDetails(
  token: string,
  body: { answer_token: string; name: string | null; email: string | null; phone: string | null; email_ok: boolean; whatsapp_ok: boolean },
): Promise<Sent<{ kept: boolean }>> {
  const result = await client().POST("/api/v1/pay/quiz/{token}/details", {
    params: { path: { token } },
    body,
    cache: "no-store",
  });
  return result.data ? { data: result.data } : { error: result.error };
}
