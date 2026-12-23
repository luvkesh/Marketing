"use server";

import { createApiClient } from "@mos/api-client";
import { redirect } from "next/navigation";

import { api, data } from "@/lib/api";
import { readAccounts, rememberOrg } from "@/lib/auth";
import { config } from "@/lib/config";
import { countryChoices, currencyOf, DEFAULT_COUNTRY, zoneFor } from "@/lib/countries";
import { sameName } from "@/lib/names";

export interface FormState {
  error?: string;
}

export async function createOrganization(_prev: FormState, formData: FormData): Promise<FormState> {
  const name = String(formData.get("name") ?? "").trim();
  const brandName = String(formData.get("brand_name") ?? "").trim();
  if (!name || !brandName) return { error: "Both names are required." };
  // With several accounts signed in, the person picks which one owns the new business.
  const slot = Number(formData.get("account") ?? "");
  const chosen = (await readAccounts()).find((a) => a.slot === slot && !a.signedOut);
  const client = chosen ? createApiClient(config().apiUrl, chosen.accessToken) : await api("/o");
  // Two businesses with one name can't be told apart in "Open a business".
  const me = await client.GET("/api/v1/me");
  const existing = (me.data?.memberships ?? []).map((m) => m.organization_name).find((n) => sameName(name, [n]));
  if (existing !== undefined) {
    // The name as it is saved, not as typed ("kerala TOURS" for "Kerala Tours").
    return { error: `You already have a business called ${existing}. Give this one a name you can tell apart.` };
  }
  // Where the business is sets its currency and the first brand's clock: the browser's own
  // time zone when it is one of that country's, else the country's main one.
  const picked = String(formData.get("country") ?? "").toUpperCase();
  const country = countryChoices(DEFAULT_COUNTRY).includes(picked) ? picked : DEFAULT_COUNTRY;
  const timezone = zoneFor(country, String(formData.get("browser_zone") ?? ""));
  const result = await client.POST("/api/v1/orgs", {
    body: { name, brand_name: brandName, default_currency: currencyOf(country) ?? "INR", country, timezone },
  });
  if (!result.data) {
    return { error: "The business could not be created. Check the names and try again." };
  }
  const org = result.data;
  const owner = chosen ?? (await readAccounts()).find((a) => !a.signedOut);
  if (owner) await rememberOrg(owner, org.id);
  const brands = data(
    await client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org.id } } }),
  );
  // A new business goes through the guided setup first (backlog 1.4.6).
  redirect(`/o/${org.id}/b/${brands[0]?.id ?? ""}/setup`);
}
