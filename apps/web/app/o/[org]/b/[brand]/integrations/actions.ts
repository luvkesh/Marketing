"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { signInReturn } from "@/lib/integrations";
import { api } from "@/lib/api";
import { config } from "@/lib/config";
import { type FormState, problemState, text } from "@/lib/form";
import { connectAllText, fieldsInvalidMessage, platformLabel, syncSummary, syncWindowError } from "@/lib/integrations";
import { PLATFORM_CALLBACK_PATH, PLATFORM_SIGN_IN_COOKIE, type PlatformSignIn, seal } from "@/lib/session";
import { todayIn } from "@/lib/when";

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/integrations`;
const signInPage = (org: string, brand: string, signIn: string) => `${base(org, brand)}/sign-ins/${signIn}`;

/**
 * Starts a platform sign-in and sends the person to the provider. A sealed cookie, sent
 * only to the callback, remembers which brand and sign-in the provider's answer is for;
 * the API checks the single-use state in that answer.
 */
export async function startSignIn(org: string, brand: string, platform: string, prev: FormState): Promise<FormState> {
  return startSignInFrom(org, brand, platform, null, prev);
}

/** As startSignIn, coming back to `returnTo` (a page of the same brand, such as the guided setup) when done. */
export async function startSignInFrom(
  org: string,
  brand: string,
  platform: string,
  returnTo: string | null,
  _prev: FormState,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/sign-ins", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { platform },
  });
  if (result.error) return problemState(result.error);
  const target = result.data.authorization_url;
  if (!target.startsWith("https://")) return { error: "The sign-in address was not secure, so it was not opened." };
  const cfg = config();
  const expiresAt = Math.floor(new Date(result.data.sign_in.expires_at).getTime() / 1000);
  const back = signInReturn(returnTo, org, brand);
  const pending: PlatformSignIn = { org, brand, signInId: result.data.sign_in.id, ...(back ? { returnTo: back.href } : {}) };
  (await cookies()).set(
    PLATFORM_SIGN_IN_COOKIE,
    await seal(pending, cfg.sessionSecret, PLATFORM_SIGN_IN_COOKIE, expiresAt),
    {
      httpOnly: true,
      secure: cfg.webUrl.startsWith("https://"),
      // Lax: sent on the provider's top-level redirect back, never on cross-site requests.
      sameSite: "lax",
      path: PLATFORM_CALLBACK_PATH,
      expires: new Date(expiresAt * 1000),
    },
  );
  redirect(target);
}

export async function connectFromSignIn(
  org: string,
  brand: string,
  signIn: string,
  accountRef: string,
  _prev: FormState,
): Promise<FormState> {
  const client = await api(signInPage(org, brand, signIn));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/sign-ins/{sign_in_id}/connect", {
    params: { path: { org_id: org, brand_id: brand, sign_in_id: signIn } },
    body: { account_ref: accountRef },
  });
  revalidatePath(signInPage(org, brand, signIn));
  revalidatePath(base(org, brand));
  if (result.error) return problemState(result.error);
  const verb = result.response.status === 201 ? "connected" : "was already connected";
  return { ok: `${platformLabel(result.data.platform)} account "${result.data.display_name}" ${verb}.` };
}

/**
 * Connects every account a sign-in listed that is not connected yet, one after the other, so
 * a person with one Page and one Instagram account presses once. Each still passes the
 * action gateway on its own; the first refusal stops the rest and says how far it got.
 */
export async function connectAllFromSignIn(
  org: string,
  brand: string,
  signIn: string,
  accountRefs: string[],
  _prev: FormState,
): Promise<FormState> {
  const client = await api(signInPage(org, brand, signIn));
  const names: string[] = [];
  const already: string[] = [];
  for (const accountRef of accountRefs) {
    const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/sign-ins/{sign_in_id}/connect", {
      params: { path: { org_id: org, brand_id: brand, sign_in_id: signIn } },
      body: { account_ref: accountRef },
    });
    if (result.error) {
      revalidatePath(signInPage(org, brand, signIn));
      revalidatePath(base(org, brand));
      const state = problemState(result.error);
      return names.length && state.error ? { ...state, error: `Connected ${names.join(", ")}, then stopped: ${state.error}` } : state;
    }
    // 201 connected it now; 200 means it already was.
    (result.response.status === 201 ? names : already).push(`"${result.data.display_name}"`);
  }
  revalidatePath(signInPage(org, brand, signIn));
  revalidatePath(base(org, brand));
  return { ok: connectAllText(names, already) };
}

/**
 * Connects an account with what the person pasted from the platform's own settings (a
 * Mastodon access token, a Discord webhook link). The API checks it with the platform and
 * seals it; it is never sent back or shown again.
 */
export async function connectWithToken(
  org: string,
  brand: string,
  platform: string,
  asked: { key: string; label: string }[],
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(base(org, brand));
  const fields = Object.fromEntries(asked.map(({ key }) => [key, text(form, key)]));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/tokens", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { platform, fields },
  });
  revalidatePath(base(org, brand));
  // The API names the fields that do not look right by key; say which, by their labels.
  if (result.error && isProblem(result.error) && result.error.code === "fields_invalid" && Array.isArray(result.error.detail)) {
    const bad = new Set(result.error.detail.map(String));
    const labels = asked.filter(({ key }) => bad.has(key)).map(({ label }) => label);
    if (labels.length) return { error: fieldsInvalidMessage(labels, platformLabel(platform)) };
  }
  if (result.error) return problemState(result.error);
  const verb = result.response.status === 201 ? "connected" : "was already connected";
  return { ok: `${platformLabel(result.data.platform)} account "${result.data.display_name}" ${verb}.` };
}

export async function connectAccount(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  // The browser's "required" lets a name of only spaces through.
  if (!text(form, "display_name")) return { error: "Give it a display name, for example Main Instagram." };
  if (!text(form, "account_ref")) return { error: "Enter the platform's ID for the account." };
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      platform: text(form, "platform"),
      display_name: text(form, "display_name"),
      account_ref: text(form, "account_ref"),
    },
  });
  revalidatePath(base(org, brand));
  if (result.error) return problemState(result.error);
  const verb = result.response.status === 201 ? "connected" : "was already connected";
  return { ok: `${platformLabel(result.data.platform)} account "${result.data.display_name}" ${verb}.` };
}

export async function revokeAccount(org: string, brand: string, account: string, _prev: FormState): Promise<FormState> {
  const client = await api(base(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/{account_id}/revoke", {
    params: { path: { org_id: org, brand_id: brand, account_id: account } },
    body: {},
  });
  revalidatePath(base(org, brand));
  if (result.error) return problemState(result.error);
  return { ok: "Disconnected. Its numbers stay in measurement with their history." };
}

export async function syncAccount(
  org: string,
  brand: string,
  account: string,
  timeZone: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const [start, end] = [text(form, "window_start"), text(form, "window_end")];
  const wrong = syncWindowError(start, end, todayIn(timeZone));
  if (wrong) return { error: wrong };
  const client = await api(base(org, brand));
  const resource = text(form, "resource");
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations/{account_id}/sync", {
    params: { path: { org_id: org, brand_id: brand, account_id: account } },
    body: {
      resource,
      window_start: start,
      window_end: end,
    },
  });
  // An expired sign-in changes the account's status even though the sync failed.
  revalidatePath(base(org, brand));
  if (result.error) return problemState(result.error);
  return { ok: syncSummary(result.data, resource) };
}
