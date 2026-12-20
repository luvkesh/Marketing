import "server-only";

import { createApiClient, type ApiClient } from "@mos/api-client";

import { readAccounts, requireSession } from "@/lib/auth";
import { config } from "@/lib/config";
import type { Session } from "@/lib/session";

import { invitationPath } from "./path";

type Body = { organization_id: string; invitation_id: string; token: string };

/**
 * Which signed-in account an invitation is for. With several accounts here, the one the
 * invitation was sent to; otherwise the first account, which the page tells to switch.
 */
export async function invitationAccount(
  org: string,
  invitation: string,
  token: string,
): Promise<{ session: Session; client: ApiClient }> {
  const here = invitationPath(org, invitation, token);
  const first = await requireSession(here);
  const body: Body = { organization_id: org, invitation_id: invitation, token };
  const live = (await readAccounts()).filter((a) => !a.signedOut);
  if (live.length > 1) {
    for (const account of live) {
      const client = createApiClient(config().apiUrl, account.accessToken);
      const result = await client.POST("/api/v1/invitations/preview", { body }).catch(() => null);
      if (result?.data?.for_signed_in_person) return { session: account, client };
    }
  }
  return { session: first, client: createApiClient(config().apiUrl, first.accessToken) };
}
