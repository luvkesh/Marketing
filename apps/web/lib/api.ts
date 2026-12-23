import "server-only";

import { createApiClient, isProblem, type ApiClient, type Problem } from "@mos/api-client";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import { apiGuard } from "./api-guard";
import { addressNotValid } from "./api-problems";
import { requireSession } from "./auth";
import { config } from "./config";
import { forbiddenDigest } from "./forbidden";
import { setCountryForNumbers } from "./numbers";

export class ApiError extends Error {
  /** Set for a refusal of the person's role (lib/forbidden), read by the error boundary. */
  digest?: string;

  constructor(public readonly problem: Problem) {
    super(problem.title);
  }
}

const ORG_PATH = /^\/o\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:\/|$)/i;

/** The organization's country, read once for each request (and never failing the page). */
const countryOf = cache(async (org: string, apiUrl: string, token: string): Promise<string | null> => {
  try {
    const result = await createApiClient(apiUrl, token).GET("/api/v1/orgs/{org_id}", {
      params: { path: { org_id: org } },
    });
    return result.data?.country ?? null;
  } catch {
    return null;
  }
});

export async function api(returnTo: string): Promise<ApiClient> {
  const session = await requireSession(returnTo);
  const org = ORG_PATH.exec(returnTo)?.[1];
  if (org) {
    // Counts on this page are grouped the way the organization's country writes them.
    const country = await countryOf(org, config().apiUrl, session.accessToken);
    if (country) setCountryForNumbers(country);
  }
  // A broken, garbled or hanging answer becomes a Problem the page can explain (lib/api-guard.ts).
  const client = createApiClient(config().apiUrl, session.accessToken);
  client.use(apiGuard());
  return client;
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
  const error = new ApiError(problem);
  // A page this role does not open: the error page says which right it needs.
  if (status === 403 && problem.code === "forbidden") error.digest = forbiddenDigest(problem.detail);
  throw error;
}

/**
 * The roles this business made, for "who can" sentences (lib/roles.ts `whoCan`). Read with
 * the person's own rights (members.read): a failure leaves them out rather than failing the page.
 */
export async function ownRoles(
  client: ApiClient,
  org: string,
): Promise<{ name: string; permissions: string[]; status: string }[]> {
  try {
    const r = await client.GET("/api/v1/orgs/{org_id}/roles", { params: { path: { org_id: org } } });
    return r.data?.custom ?? [];
  } catch {
    return [];
  }
}
