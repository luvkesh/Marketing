import "server-only";

import { createPublicApiClient } from "@mos/api-client";

import { config } from "./config";
import { visitor } from "./own-sign-in";

/**
 * Company sign-in (single sign-on, backlog 9.1.1): the login provider's organization a work
 * email's company signs in through. The sign-in route then starts the usual sign-in with it,
 * and the provider (WorkOS AuthKit) sends the person to their company's own sign-in page.
 */
export type CompanySignIn =
  | { kind: "found"; organization: string }
  | { kind: "not_set_up" }
  | { kind: "not_offered" }
  | { kind: "busy" };

/** WorkOS organization ids: org_ and 26 capitals or digits. Anything else is not passed on. */
const ORGANIZATION = /^org_[0-9A-Z]{26}$/;

export function isOrganizationId(value: string | null | undefined): value is string {
  return typeof value === "string" && ORGANIZATION.test(value);
}

export async function findCompanySignIn(email: string): Promise<CompanySignIn> {
  // The API budgets lookups per visitor; every call comes from this server, so it passes on
  // the visitor's address (the one the load balancer added) for the API to count by.
  const { ipAddress } = await visitor();
  const result = await createPublicApiClient(config().apiUrl).POST("/api/v1/sign-in/company", {
    body: { email },
    cache: "no-store",
    ...(ipAddress ? { headers: { "X-Forwarded-For": ipAddress } } : {}),
  });
  if (result.data && isOrganizationId(result.data.organization_id)) {
    return { kind: "found", organization: result.data.organization_id };
  }
  const status = result.response.status;
  const code = (result.error as { code?: string } | undefined)?.code;
  if (status === 404 && code === "company_sign_in_not_offered") return { kind: "not_offered" };
  if (status === 404 || status === 422) return { kind: "not_set_up" };
  if (status === 429) return { kind: "busy" };
  throw new Error(`Company sign-in could not be checked (${status})`);
}
