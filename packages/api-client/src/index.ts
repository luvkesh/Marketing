/**
 * Typed client for the MOS API, generated from the FastAPI OpenAPI document.
 *
 * Regenerate after any API change:
 *   cd apps/api && uv run python -m mos.cli openapi > ../../packages/api-client/openapi.json
 *   pnpm --filter @mos/api-client generate
 * CI fails when either file is out of date.
 */
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type { components, paths };
export type Schemas = components["schemas"];

export type ApiClient = ReturnType<typeof createClient<paths>>;

export function createApiClient(baseUrl: string, accessToken: string): ApiClient {
  return createClient<paths>({
    baseUrl,
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

/**
 * For the few public routes that take no sign-in, such as the unsubscribe links in campaign
 * email, where a signed token in the path is the only credential.
 */
export function createPublicApiClient(baseUrl: string): ApiClient {
  return createClient<paths>({ baseUrl });
}

/** RFC 9457 problem details as returned by the API. */
export interface Problem {
  type?: string;
  title: string;
  status: number;
  code: string;
  detail?: unknown;
}

export function isProblem(value: unknown): value is Problem {
  return (
    typeof value === "object" &&
    value !== null &&
    "code" in value &&
    "status" in value &&
    typeof (value as Problem).code === "string"
  );
}
