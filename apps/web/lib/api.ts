import "server-only";

import { createApiClient, isProblem, type ApiClient, type Problem } from "@mos/api-client";
import { notFound, redirect } from "next/navigation";

import { addressNotValid } from "./api-problems";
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

/** Where members land when the platform operator has suspended their organization. */
export const SUSPENDED_NOTICE = "/o?notice=suspended";

/**
 * Unwraps an openapi-fetch result. 401 sends the user to sign in again, 404 renders the
 * not-found page (the API answers 404 for anything outside the caller's organizations), and
 * so does an address whose id is not an id (the API answers 422 for `/ads/abc`), a
 * suspended organization sends them back to their organizations with an explanation, and
 * any other problem is raised for the nearest error boundary or form to show.
 */
export function data<T>(
  result: { data?: T; error?: unknown; response: Response },
  returnTo = "/o",
): T {
  if (result.data !== undefined) return result.data;
  const status = result.response.status;
  if (status === 401) redirect(`/auth/login?returnTo=${encodeURIComponent(returnTo)}`);
  if (status === 404 || addressNotValid(status, result.error)) notFound();
  if (status === 403 && isProblem(result.error) && result.error.code === "organization_suspended") {
    redirect(SUSPENDED_NOTICE);
  }
  const problem: Problem = isProblem(result.error)
    ? result.error
    : { title: "Unexpected API response", status, code: "unexpected" };
  throw new ApiError(problem);
}
