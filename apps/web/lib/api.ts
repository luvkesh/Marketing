import "server-only";

import { createApiClient, isProblem, type ApiClient, type Problem } from "@mos/api-client";
import { notFound, redirect } from "next/navigation";

import { requireSession } from "./auth";
import { config } from "./config";

export class ApiError extends Error {
  constructor(public readonly problem: Problem) {
    super(problem.title);
  }
}

export async function api(returnTo: string): Promise<ApiClient> {
  const session = await requireSession(returnTo);
  return createApiClient(config().apiUrl, session.accessToken);
}

/**
 * Unwraps an openapi-fetch result. 401 sends the user to sign in again, 404 renders the
 * not-found page (the API answers 404 for anything outside the caller's organizations),
 * and any other problem is raised for the nearest error boundary or form to show.
 */
export function data<T>(
  result: { data?: T; error?: unknown; response: Response },
  returnTo = "/o",
): T {
  if (result.data !== undefined) return result.data;
  const status = result.response.status;
  if (status === 401) redirect(`/auth/login?returnTo=${encodeURIComponent(returnTo)}`);
  if (status === 404) notFound();
  const problem: Problem = isProblem(result.error)
    ? result.error
    : { title: "Unexpected API response", status, code: "unexpected" };
  throw new ApiError(problem);
}
