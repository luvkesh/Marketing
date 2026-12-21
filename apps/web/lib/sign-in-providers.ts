/**
 * Sign in with Google, Apple or Microsoft (owner, 2026-12-20). The login provider (WorkOS
 * AuthKit) runs these sign-ins once each is switched on in its dashboard (Authentication,
 * then the provider); the web app shows a button for each one listed in
 * MOS_SIGN_IN_PROVIDERS and asks AuthKit to go straight to that provider.
 */
export const SIGN_IN_PROVIDERS = {
  google: { label: "Google", workos: "GoogleOAuth" },
  apple: { label: "Apple", workos: "AppleOAuth" },
  microsoft: { label: "Microsoft", workos: "MicrosoftOAuth" },
} as const;

export type SignInProvider = keyof typeof SIGN_IN_PROVIDERS;

export function isSignInProvider(value: string | null | undefined): value is SignInProvider {
  return typeof value === "string" && Object.hasOwn(SIGN_IN_PROVIDERS, value);
}

/** "google,apple" → ["google", "apple"], in the fixed order; an unknown name is an error. */
export function parseSignInProviders(value: string | undefined): SignInProvider[] {
  const named = (value ?? "")
    .split(",")
    .map((v) => v.trim().toLowerCase())
    .filter(Boolean);
  for (const name of named) {
    if (!isSignInProvider(name)) {
      throw new Error(`MOS_SIGN_IN_PROVIDERS: unknown provider "${name}" (use google, apple, microsoft)`);
    }
  }
  return (Object.keys(SIGN_IN_PROVIDERS) as SignInProvider[]).filter((p) => named.includes(p));
}
