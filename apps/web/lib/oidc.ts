import "server-only";

import * as client from "openid-client";

import { config } from "./config";

let discovered: Promise<client.Configuration> | undefined;

export function oidcConfiguration(): Promise<client.Configuration> {
  const oidc = config().oidc;
  if (!oidc) throw new Error("OIDC is not configured");
  discovered ??= client.discovery(
    new URL(oidc.issuer),
    oidc.clientId,
    undefined,
    oidc.clientSecret ? client.ClientSecretPost(oidc.clientSecret) : client.None(),
  );
  return discovered;
}

export const callbackUrl = (): string => `${config().webUrl}/auth/callback`;
