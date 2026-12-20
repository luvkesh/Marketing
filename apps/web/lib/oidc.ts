import "server-only";

import * as client from "openid-client";

import { config } from "./config";

const discovered = new Map<string, Promise<client.Configuration>>();

/**
 * The provider's configuration for the product's client, or with `admin` for the platform
 * admin sign-in's own client when one is set (a public PKCE client, no secret).
 */
export function oidcConfiguration(admin = false): Promise<client.Configuration> {
  const oidc = config().oidc;
  if (!oidc) throw new Error("OIDC is not configured");
  const own = admin && oidc.adminClientId ? oidc.adminClientId : undefined;
  const clientId = own ?? oidc.clientId;
  let found = discovered.get(clientId);
  if (!found) {
    found = client.discovery(
      new URL(oidc.issuer),
      clientId,
      undefined,
      !own && oidc.clientSecret ? client.ClientSecretPost(oidc.clientSecret) : client.None(),
    );
    discovered.set(clientId, found);
  }
  return found;
}

/** The admin sign-in is set up: its own client, or its own audience at the same client. */
export function adminSignInConfigured(): boolean {
  const oidc = config().oidc;
  return Boolean(oidc && (oidc.adminClientId || oidc.adminAudience));
}

export const callbackUrl = (): string => `${config().webUrl}/auth/callback`;
