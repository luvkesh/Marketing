"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { ALREADY_SENT, STALE_PAGE, keyFor, replayed, sentProblem } from "@/lib/idempotency";
import { FIELDS, newPageMissing, plainZone, siteAddressProblem } from "@/lib/sites";
import { pagesFrom, problemUrl, readable, sentence } from "@/lib/vitals";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/website`;

/** Adds the brand's site: through a connected CMS account, or a person changes it (assisted). */
export async function addSite(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const account = optional(form, "integration_account_id");
  const baseUrl = optional(form, "base_url");
  const problem = siteAddressProblem(account, baseUrl);
  if (problem) return { error: problem };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { name: text(form, "name"), integration_account_id: account, base_url: baseUrl },
  });
  if (result.error) return problemState(plainZone(result.error));
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/${result.data.id}`);
}

/** A zone the brand adds: the product never changes pages there. Needs a recent second factor. */
export async function addZone(org: string, brand: string, site: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${site}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/zones", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
    body: { kind: "path", pattern: text(form, "pattern"), reason: text(form, "reason") },
  });
  if (result.error) return problemState(plainZone(result.error));
  revalidatePath(`${root(org, brand)}/${site}`);
  return { ok: `Protected: ${result.data.pattern}.` };
}

export async function removeZone(
  org: string,
  brand: string,
  site: string,
  zone: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${site}`);
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/zones/{zone_id}", {
    params: { path: { org_id: org, brand_id: brand, site_id: site, zone_id: zone } },
  });
  if (result.error) return problemState(plainZone(result.error));
  revalidatePath(`${root(org, brand)}/${site}`);
  return { ok: "Removed." };
}

/** Archives a site added by mistake or no longer used; its address can then back a new site. */
export async function archiveSite(org: string, brand: string, site: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${site}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/archive", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  redirect(root(org, brand));
}

/** Drafts a change of one page: an update (`page_ref`) or a new page (`page_kind`, `slug`). */
export async function draftChange(
  org: string,
  brand: string,
  site: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const fields: Record<string, string> = {};
  for (const field of FIELDS) {
    const value = form.get(field);
    if (typeof value === "string") fields[field] = field === "body" ? value : value.trim();
  }
  const pageRef = optional(form, "page_ref");
  // Said here, in the app's own words, rather than by the browser's bubble.
  const missing = pageRef ? null : newPageMissing(fields);
  if (missing) return { error: missing };
  const client = await api(`${root(org, brand)}/${site}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
    body: pageRef
      ? { fields, page_ref: pageRef }
      : { fields, page_kind: optional(form, "page_kind"), slug: optional(form, "slug") },
  });
  if (result.error) return problemState(plainZone(result.error));
  revalidatePath(`${root(org, brand)}/${site}`);
  redirect(`${root(org, brand)}/${site}/changes/${result.data.id}`);
}

type Step = "submit" | "publish" | "rollback";

const DONE: Record<Step, string> = {
  submit: "Sent for review. Its checks ran; a person who did not write it decides.",
  publish: "Queued: it goes out as you once your rules allow it, and shows Published once your website editor and the live page both show it.",
  rollback: "Rollback queued: the page is put back as it was, as you, once your rules allow it.",
};

/** Sends a draft for review, or asks to publish an approved change or roll back a published one. */
export async function changeStep(
  org: string,
  brand: string,
  site: string,
  change: string,
  step: Step,
  pageKey: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const here = `${root(org, brand)}/${site}/changes/${change}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand, site_id: site, change_id: change };
  // Made when the page was shown, so pressing again asks once (Send for review needs none).
  const made = keyFor(`site-${step}`, pageKey);
  if (!made && step !== "submit") return STALE_PAGE;
  const key = { idempotency_key: made ?? "" };
  const result =
    step === "submit"
      ? await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes/{change_id}/submit", {
          params: { path },
        })
      : step === "publish"
        ? await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes/{change_id}/publish", {
            params: { path },
            body: key,
          })
        : await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes/{change_id}/rollback", {
            params: { path },
            body: key,
          });
  if (result.error) return sentProblem(result.error, (e) => problemState(plainZone(e)));
  revalidatePath(here);
  revalidatePath(`${root(org, brand)}/${site}`);
  if (step === "rollback" && result.data) redirect(`${root(org, brand)}/${site}/changes/${result.data.id}`);
  if (step === "publish" && replayed(result)) return { ok: ALREADY_SENT };
  return { ok: DONE[step] };
}

/** A reviewer's call: approve (its checks passed) or reject with a note. */
export async function decideChange(
  org: string,
  brand: string,
  site: string,
  change: string,
  decision: "approved" | "rejected",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const note = optional(form, "note");
  if (decision === "rejected" && !note) return { error: "Say why it is rejected." };
  const here = `${root(org, brand)}/${site}/changes/${change}`;
  const client = await api(here);
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes/{change_id}/decision",
    {
      params: { path: { org_id: org, brand_id: brand, site_id: site, change_id: change } },
      body: { decision, note },
    },
  );
  if (result.error) return problemState(plainZone(result.error));
  revalidatePath(here);
  return { ok: decision === "approved" ? "Approved. It can be published now." : "Rejected." };
}

// Codes said here for a site's speed; other problems keep the API's own words.
const VITALS_MESSAGES: Record<string, string> = {
  not_web_vitals: "That service does not read page speed (Core Web Vitals).",
  no_web_vitals_account: "Start reading this site's page speed first.",
  realm_mismatch: "A simulated page speed service reads only demo sites, and a real one only real sites.",
};

function vitalsProblem(error: unknown): FormState {
  const state = problemState(error);
  const code = isProblem(error) ? error.code : "";
  if (VITALS_MESSAGES[code]) return { ...state, error: VITALS_MESSAGES[code] };
  // Which of the lines typed is wrong: the API names it beside its reason.
  const line = isProblem(error) && code === "invalid_page" ? problemUrl(error.detail) : null;
  if (line && state.error) return { ...state, error: `${readable(line)}: ${sentence(state.error)}` };
  return state.error ? { ...state, error: sentence(state.error) } : state;
}

/** Connects the account that reads the site's Core Web Vitals (through the Action Gateway). */
export async function connectVitals(
  org: string,
  brand: string,
  site: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  // Made when the page was shown, so pressing again connects once.
  const key = keyFor("vitals", pageKey);
  if (!key) return STALE_PAGE;
  const client = await api(`${root(org, brand)}/${site}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/vitals", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
    body: { platform: text(form, "platform"), idempotency_key: key },
  });
  if (result.error) return sentProblem(result.error, vitalsProblem);
  revalidatePath(`${root(org, brand)}/${site}`);
  return { ok: "Connected. Field numbers are read once a day." };
}

/** Sets the pages read each day beside the whole site: one per line, paths or addresses. */
export async function trackPages(
  org: string,
  brand: string,
  site: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const urls = pagesFrom(String(form.get("pages") ?? ""));
  const client = await api(`${root(org, brand)}/${site}`);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/vitals/pages", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
    body: { urls },
  });
  if (result.error) return vitalsProblem(result.error);
  revalidatePath(`${root(org, brand)}/${site}`);
  const count = result.data.account?.tracked_urls.length ?? 0;
  return { ok: count === 0 ? "Only the whole site is read now." : `${count} page${count === 1 ? "" : "s"} read each day.` };
}

/** One lab run of one page, as a phone or a desktop loads it. */
export async function runLab(org: string, brand: string, site: string, _prev: FormState, form: FormData): Promise<FormState> {
  const device = text(form, "form_factor") === "desktop" ? "desktop" : "phone";
  const client = await api(`${root(org, brand)}/${site}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/vitals/lab-runs", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
    body: { url: text(form, "url"), form_factor: device },
  });
  if (result.error) return vitalsProblem(result.error);
  revalidatePath(`${root(org, brand)}/${site}`);
  return { ok: `Test load stored (${device}).` };
}

// Codes said here for the accounts that read a site's pages; others keep the API's words.
const PAGE_MESSAGES: Record<string, string> = {
  account_does_not_cover_site: "That account does not read this site's pages.",
  no_page_reads: "That account does not read single pages.",
  realm_mismatch: "Demo accounts read demo sites, and live accounts live ones.",
  too_many_accounts: "At most four accounts read a site's pages.",
  site_archived: "This site is archived.",
};

/** Sets the Search Console and Analytics accounts that read the site's pages. */
export async function setPageAccounts(
  org: string,
  brand: string,
  site: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const ids = form.getAll("account_ids").map(String);
  const client = await api(`${root(org, brand)}/${site}`);
  const result = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/page-accounts", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
    body: { account_ids: ids },
  });
  if (result.error) {
    const state = problemState(plainZone(result.error));
    const code = isProblem(result.error) ? result.error.code : "";
    return PAGE_MESSAGES[code] ? { ...state, error: PAGE_MESSAGES[code] } : state;
  }
  revalidatePath(`${root(org, brand)}/${site}`);
  const n = result.data.accounts.length;
  return {
    ok:
      n === 0
        ? "No account reads this site's pages now."
        : `${n} account${n === 1 ? " reads" : "s read"} this site's pages. A change's page is read once it is live.`,
  };
}

/** Asks the SEO strategist for proposals: the pages and the evidence are read now. */
export async function askSeo(org: string, brand: string, site: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${site}/seo`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/seo-suggestions", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
    body: {},
  });
  if (result.error) return problemState(plainZone(result.error));
  revalidatePath(`${root(org, brand)}/${site}`, "layout");
  redirect(`${root(org, brand)}/${site}/seo/${result.data.id}`);
}

/** Accepts a proposal into a site change draft (and opens it), or rejects it with a note. */
export async function decideSeo(
  org: string,
  brand: string,
  site: string,
  suggestion: string,
  index: number,
  accept: boolean,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(`${root(org, brand)}/${site}/seo/${suggestion}`);
  const params = { path: { org_id: org, brand_id: brand, site_id: site, suggestion_id: suggestion, index } };
  if (accept) {
    const result = await client.POST(
      "/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/seo-suggestions/{suggestion_id}/proposals/{index}/accept",
      { params },
    );
    if (result.error) return problemState(plainZone(result.error));
    revalidatePath(`${root(org, brand)}/${site}`, "layout");
    redirect(`${root(org, brand)}/${site}/changes/${result.data.change.id}`);
  }
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/seo-suggestions/{suggestion_id}/proposals/{index}/reject",
    { params, body: { note: optional(form, "note") } },
  );
  if (result.error) return problemState(plainZone(result.error));
  revalidatePath(`${root(org, brand)}/${site}`, "layout");
  return { ok: "Rejected." };
}

/** Drafts approved website content as a new page of the site (6.4.1), then opens the draft. */
export async function draftPageFromContent(
  org: string,
  brand: string,
  adaptation: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const site = text(form, "site_id");
  if (!site) return { error: "Choose the site." };
  const client = await api(`/o/${org}/b/${brand}/studio/adaptations/${adaptation}`);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes/from-content", {
    params: { path: { org_id: org, brand_id: brand, site_id: site } },
    body: { adaptation_id: adaptation, page_kind: optional(form, "page_kind"), slug: optional(form, "slug") },
  });
  if (result.error) return problemState(plainZone(result.error));
  revalidatePath(`/o/${org}/b/${brand}/studio/adaptations/${adaptation}`);
  revalidatePath(`${root(org, brand)}/${site}`);
  redirect(`${root(org, brand)}/${site}/changes/${result.data.id}`);
}
