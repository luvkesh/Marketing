"use server";

import { isProblem, type Schemas } from "@mos/api-client";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { api } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { type FormState, optional, problemState, text } from "@/lib/form";
import { andList, languageCodesOf, languageNamesOf, languagesFromSetup, languagesNotWritten } from "@/lib/languages";
import { CATEGORIES, oneOf } from "@/lib/objectives";
import { MAX_PAGES } from "@/lib/website";
import {
  BUSINESS_MODELS,
  setupCountries,
  QUICK_GOALS,
  domainOf,
  instagramHandleOf,
  nextStep,
  nextTwelveMonths,
  spendAnswer,
  adPlatformForm,
} from "@/lib/onboarding";

type Language = Schemas["LanguagesIn"]["main_language"];

type Profile = Schemas["CompanyProfileContent"];

/** Why an Instagram username was refused, in the words the person needs to fix it. */
function instagramProblem(value: string): string {
  const typed = value
    .trim()
    .replace(/^https?:\/\/(www\.)?instagram\.com\//i, "")
    .replace(/^instagram\.com\//i, "")
    .replace(/^@/, "")
    .split(/[/?#]/)[0] ?? "";
  if (typed.length > 30) return `An Instagram username has at most 30 characters; this one has ${typed.length}.`;
  return "Write the Instagram username, such as @example. It has only letters, numbers, full stops and underscores.";
}

type BusinessModel = NonNullable<Profile["business_models"]>[number];

const base = (org: string, brand: string) => `/o/${org}/b/${brand}/setup`;
const at = (org: string, brand: string, step: string) => `${base(org, brand)}?step=${step}`;

/** Everything in the saved profile, so a step that asks about part of it changes only that part. */
function carried(previous: Profile | undefined): Profile {
  return {
    seasonality: previous?.seasonality ?? [],
    existing_marketing_assets: previous?.existing_marketing_assets ?? [],
    strengths: previous?.strengths ?? [],
    weaknesses: previous?.weaknesses ?? [],
    legal_identity: previous?.legal_identity ?? null,
    postal_address: previous?.postal_address ?? null,
    business_objectives_summary: previous?.business_objectives_summary ?? null,
    marketing_history: previous?.marketing_history ?? null,
    industry: previous?.industry ?? null,
    business_category: previous?.business_category ?? null,
    website: previous?.website ?? null,
    instagram: previous?.instagram ?? null,
    products_and_services_summary: previous?.products_and_services_summary ?? null,
    business_models: previous?.business_models ?? [],
    languages: previous?.languages ?? [],
    sales_channels: previous?.sales_channels ?? [],
    unique_selling_propositions: previous?.unique_selling_propositions ?? [],
    marketing_budget_summary: previous?.marketing_budget_summary ?? null,
  };
}

/** Each chip's value once, trimmed; free-text chips post one input per value. */
const chips = (form: FormData, key: string): string[] => [
  ...new Set(
    form
      .getAll(key)
      .map((v) => String(v).trim())
      .filter(Boolean),
  ),
];

/**
 * The first step: the website and Instagram page. Saves both on the company profile and, for
 * the website, starts reading it (the scan follows by itself); the next screen waits for it.
 */
export async function startSetup(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const website = text(form, "website");
  const instagram = text(form, "instagram");
  if (!website && !instagram) return { error: "Give us your website or your Instagram page, or skip this step." };
  const domain = website ? domainOf(website) : null;
  if (website && !domain) return { error: "Write the website as an address, such as example.com." };
  const handle = instagram ? instagramHandleOf(instagram) : null;
  if (instagram && !handle) return { error: instagramProblem(instagram) };
  const client = await api(at(org, brand, "start"));
  const params = { params: { path: { org_id: org, brand_id: brand } } };
  const current = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", params);
  const before = current.data?.content.website ? domainOf(current.data.content.website) : null;
  // The saved website was confirmed when it was given; a new address needs a fresh tick.
  if (domain && domain !== before && form.get("confirm_website") !== "on") {
    return { error: "Tick that the website is your own so your AI team may read it." };
  }
  const content: Profile = { ...carried(current.data?.content), website: domain, instagram: handle };
  const saved = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", { ...params, body: content });
  if (saved.error) return problemState(saved.error);
  // The same website as before, already read: only the Instagram page changed, so it is not
  // read again (Your look offers Refresh for that).
  const last =
    domain && domain === before
      ? ((await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads", { params: { ...params.params, query: { limit: 1 } } })).data ?? [])[0]
      : undefined;
  const readAgain = Boolean(domain) && !(last && last.domain === domain);
  if (domain && readAgain) {
    const read = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads", {
      ...params,
      body: { domain, confirm: true, max_pages: MAX_PAGES },
    });
    // A read already running is fine when the person is coming back to this step. A new address
    // waits for it: one read runs at a time, and it is not stopped half-way.
    const running = read.error && isProblem(read.error) && read.error.code === "site_read_in_progress";
    if (running && before && before !== domain) {
      revalidatePath(base(org, brand));
      return {
        ok: `Saved ${domain}. We're still trying ${before}, and only one website is read at a time. Once that stops, Your look offers to read ${domain}.`,
      };
    }
    if (read.error && !running) {
      if (isProblem(read.error) && read.error.code === "forbidden") {
        return { error: "Saved. Only your Super Admin can ask us to read the website." };
      }
      return problemState(read.error, "Saved, but your website could not be read just now.");
    }
  }
  revalidatePath(base(org, brand));
  redirect(readAgain ? `${base(org, brand)}?step=start&reading=1` : at(org, brand, nextStep("start")));
}

/** The business step: the company profile and the countries it sells in, pre-filled from the scan. */
export async function saveBusiness(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(at(org, brand, "business"));
  const params = { params: { path: { org_id: org, brand_id: brand } } };
  // Languages and markets keeps the one list of languages, and it always has at least one.
  const picked = chips(form, "languages");
  if (languageCodesOf(picked).length === 0) {
    const notWritten = languagesNotWritten(picked);
    return {
      error: notWritten.length
        ? `Your AI team can't write in ${andList(notWritten)} yet. Add at least one language it can, such as English or Hindi.`
        : "Add at least one language you speak to customers in, such as English.",
    };
  }
  const current = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", params);
  const models = form
    .getAll("business_models")
    .map(String)
    .filter((m): m is BusinessModel => (BUSINESS_MODELS as readonly string[]).includes(m));
  const content: Profile = {
    ...carried(current.data?.content),
    industry: optional(form, "industry"),
    business_category: optional(form, "business_category"),
    products_and_services_summary: optional(form, "products_and_services_summary"),
    business_models: models,
    // Only languages the app writes in, as on Languages and markets (the rest are named on the next step).
    languages: languageNamesOf(picked),
    sales_channels: chips(form, "sales_channels"),
    unique_selling_propositions: chips(form, "unique_selling_propositions"),
    marketing_budget_summary: spendAnswer(form, current.data?.content.marketing_budget_summary),
  };
  const saved = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", { ...params, body: content });
  if (saved.error) return problemState(saved.error);

  // Languages and markets keeps the one list of languages; setup shows it and saving here makes
  // it what was picked (removing one here removes it there too).
  const setting = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/languages", params);
  const next = languagesFromSetup(picked, setting.data?.main_language);
  const same =
    next && setting.data && next.main_language === setting.data.main_language && next.languages.join() === setting.data.languages.join();
  if (next && !same) {
    const languagesSaved = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/languages", {
      ...params,
      body: { languages: next.languages as Language[], main_language: next.main_language as Language, glossary: setting.data?.glossary ?? [] },
    });
    if (languagesSaved.error) return problemState(languagesSaved.error, "Your business was saved, but its languages could not be.");
  }

  const markets = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/markets", params);
  const have = new Set((markets.data ?? []).map((m) => m.country));
  const ticked = new Set(form.getAll("countries").map(String));
  const home = await client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } });
  // A market needs at least one language: with none picked yet, the brand's main language (English if none).
  const listed = next?.languages ?? setting.data?.languages ?? [];
  const marketLanguages = (listed.length ? listed : [setting.data?.main_language ?? "en-IN"]) as Language[];
  for (const country of setupCountries(home.data?.country ?? "IN").filter((c) => ticked.has(c.code) && !have.has(c.code))) {
    const added = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/markets", {
      ...params,
      body: { country: country.code, currency: country.currency, languages: marketLanguages, places: [], region: "", status: "active" },
    });
    if (added.error) return problemState(added.error, `Your business was saved, but ${country.name} could not be added.`);
  }
  revalidatePath(base(org, brand));
  // A typed language the app cannot write in is not added; the next step says so in plain words.
  const notWritten = languagesNotWritten(picked);
  redirect(
    notWritten.length
      ? `${at(org, brand, nextStep("business"))}&not_added=${encodeURIComponent(notWritten.join(","))}`
      : at(org, brand, nextStep("business")),
  );
}

/** The goals step: each ticked goal, and one of the person's own, become goals for the next twelve months. */
export async function saveGoals(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const client = await api(at(org, brand, "goals"));
  const params = { params: { path: { org_id: org, brand_id: brand } } };
  const existing = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", params);
  const have = new Set((existing.data ?? []).map((o) => o.name.toLowerCase()));
  const ticked = new Set(form.getAll("goals").map(String));
  const wanted: { name: string; category: (typeof CATEGORIES)[number] }[] = QUICK_GOALS.filter((g) =>
    ticked.has(g.name),
  ).map((g) => ({ name: g.name, category: g.category }));
  const own = text(form, "own_goal");
  if (own) wanted.push({ name: own, category: oneOf(text(form, "own_category"), CATEGORIES, "other") });
  const fresh = wanted.filter((g) => !have.has(g.name.toLowerCase()));
  if (fresh.length === 0 && have.size === 0) {
    return { error: "Pick at least one goal, or skip this step for now." };
  }
  const year = nextTwelveMonths(new Date(), await brandTimeZone(org, brand));
  for (const [i, goal] of fresh.entries()) {
    const created = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", {
      ...params,
      body: {
        name: goal.name,
        category: goal.category,
        description: null,
        status: "active",
        // The first goal picked matters most; the order can be changed on the Goals page.
        priority: Math.min(have.size + i + 1, 5),
        timeframe_start: year.start,
        timeframe_end: year.end,
        constraints: [],
      },
    });
    if (created.error) return problemState(created.error, `"${goal.name}" could not be added.`);
  }
  revalidatePath(base(org, brand));
  redirect(at(org, brand, nextStep("goals")));
}

/** Adds one competitor; the step stays open so the person can add the next. */
export async function addCompetitor(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  // Continue sends this form too, so a competitor typed in but not yet added is not lost.
  const thenContinue = text(form, "then") === "continue";
  const name = text(form, "name");
  if (!name && thenContinue) {
    if (["website", "instagram", "notes"].some((f) => text(form, f))) {
      return { error: "Write the competitor's name to add it, or clear the boxes to go on without it." };
    }
    redirect(at(org, brand, nextStep("competitors")));
  }
  if (!name) return { error: "Write the competitor's name." };
  const website = text(form, "website");
  const domain = website ? domainOf(website) : null;
  if (website && !domain) return { error: "Write the website as an address, such as example.com." };
  const instagram = text(form, "instagram");
  const handle = instagram ? instagramHandleOf(instagram) : null;
  if (instagram && !handle) return { error: instagramProblem(instagram) };
  const client = await api(at(org, brand, "competitors"));
  if (domain) {
    const listed = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors", {
      params: { path: { org_id: org, brand_id: brand } },
    });
    const same = (listed.data ?? []).find((c) => c.domains.some((d) => domainOf(d) === domain));
    if (same) return { error: `${domain} is already on your list, as ${same.name}.` };
  }
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      name,
      domains: domain ? [domain] : [],
      social_handles: handle ? { instagram: handle } : {},
      notes: optional(form, "notes"),
    },
  });
  if (result.error) {
    const duplicate = isProblem(result.error) && result.error.code === "conflict";
    return duplicate ? { error: `${name} is already on your list.` } : problemState(result.error);
  }
  revalidatePath(base(org, brand));
  if (thenContinue) redirect(at(org, brand, nextStep("competitors")));
  return { ok: `${result.data.name} added. Add another, or continue.` };
}

export async function removeCompetitor(org: string, brand: string, competitor: string, _prev: FormState): Promise<FormState> {
  const client = await api(at(org, brand, "competitors"));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors/{competitor_id}", {
    params: { path: { org_id: org, brand_id: brand, competitor_id: competitor } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  // The row goes; so does the add form's "… added" note, which named it (the page keys the form on this).
  redirect(`${at(org, brand, "competitors")}&removed=${encodeURIComponent(competitor)}`);
}

/** Adds one of the brand's ad accounts by its IDs; the step stays open for the next. */
export async function addAdAccount(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const platform = text(form, "platform") === "google_ads" ? "google_ads" : "meta_ads";
  const fields = adPlatformForm(platform);
  // Errors name the fields as the form does ("Google Ads customer ID"), not as the API does.
  const labels = { account_ref: fields.account.label, manager_ref: fields.manager.label.replace(/ \(optional\)$/, "") };
  const digits = (v: string) => v.replace(/\D/g, "");
  const manager = optional(form, "manager_ref");
  if (manager && digits(manager) && digits(manager) === digits(text(form, "account_ref"))) {
    return { error: `The ${labels.manager_ref} is the account itself. Leave it empty unless another account looks after this one.` };
  }
  const client = await api(at(org, brand, "ads"));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-account-details", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      platform,
      account_ref: text(form, "account_ref"),
      manager_ref: manager,
      display_name: optional(form, "display_name"),
      currency: optional(form, "currency"),
      notes: null,
    },
  });
  if (result.error) {
    if (isProblem(result.error) && result.error.code === "conflict") return { error: "That ad account is already on your list." };
    const refused = problemState(result.error, undefined, labels);
    return isProblem(result.error) && result.error.code === "validation_failed" ? { ...refused, error: "That number doesn't look right." } : refused;
  }
  revalidatePath(base(org, brand));
  return { ok: "Ad account saved. Add another, or continue." };
}

export async function removeAdAccount(org: string, brand: string, detail: string, _prev: FormState): Promise<FormState> {
  const client = await api(at(org, brand, "ads"));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-account-details/{detail_id}", {
    params: { path: { org_id: org, brand_id: brand, detail_id: detail } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(base(org, brand));
  return { ok: "Removed." };
}

// --- the website step (backlog 1.4.7) ---------------------------------------------------------

/** Reads the business's website (again): the scan follows once the read finishes. */
export async function readWebsite(org: string, brand: string, back: string, _prev: FormState, form: FormData): Promise<FormState> {
  const domain = domainOf(text(form, "website"));
  if (!domain) return { error: "Write the website as an address, such as example.com." };
  if (form.get("confirm_website") !== "on") return { error: "Tick that the website is your own so we may read it." };
  const client = await api(back);
  const params = { params: { path: { org_id: org, brand_id: brand } } };
  // The address read is the business's website from now on, as on Start here.
  const current = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", params);
  if (current.data?.content.website !== domain) {
    const saved = await client.PUT("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", {
      ...params,
      body: { ...carried(current.data?.content), website: domain },
    });
    if (saved.error) return problemState(saved.error);
  }
  const read = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads", {
    ...params,
    body: { domain, confirm: true, max_pages: MAX_PAGES },
  });
  if (read.error) {
    if (isProblem(read.error) && read.error.code === "site_read_in_progress") {
      revalidatePath(back);
      const reading = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads", {
        params: { ...params.params, query: { limit: 1 } },
      });
      const other = reading.data?.[0]?.domain;
      return other && other !== domain
        ? { ok: `Saved ${domain}. We're still trying ${other}, and only one website is read at a time. Read ${domain} here once that stops.` }
        : { ok: "We're already reading your website." };
    }
    if (isProblem(read.error) && read.error.code === "forbidden") {
      return { error: "Only your Super Admin can ask us to read the website." };
    }
    return problemState(read.error, "Your website could not be read just now.");
  }
  revalidatePath(back);
  return { ok: "Reading your website. This usually takes a minute or two." };
}

/** Keeps what the person ticked: colours, fonts and logos for the brand guidelines, products for Products. */
export async function keepFromScan(org: string, brand: string, scan: string, back: string, _prev: FormState, form: FormData): Promise<FormState> {
  const picked = (name: string) => form.getAll(name).map(String);
  const body = {
    colors: picked("colors"),
    fonts: picked("fonts"),
    logos: picked("logos"),
    products: picked("products"),
    images: picked("images"),
    pictures_owned: form.get("pictures_owned") === "on",
  };
  if (!body.colors.length && !body.fonts.length && !body.logos.length && !body.products.length && !body.images.length) {
    return { error: "Tick at least one thing to keep." };
  }
  const client = await api(back);
  const kept = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/brand-scans/{scan_id}/keep", {
    params: { path: { org_id: org, brand_id: brand, scan_id: scan } },
    body,
  });
  if (kept.error) return problemState(kept.error);
  revalidatePath(back);
  const parts = [
    kept.data.sections.length ? "your brand guidelines" : null,
    kept.data.products_added || kept.data.products_updated ? "Products" : null,
  ].filter(Boolean);
  const saved = parts.length ? `Saved to ${parts.join(" and ")}.` : "";
  const n = kept.data.pictures;
  const copying = n ? ` ${n} ${n === 1 ? "picture is" : "pictures are"} being copied to your Media library.` : "";
  return { ok: `${saved}${copying}`.trim() };
}

/** Asks the brand profiler to draft the brand's voice from the pages read; drafts wait on Guidelines. */
export async function draftVoice(org: string, brand: string, siteRead: string, back: string, _prev: FormState): Promise<FormState> {
  const client = await api(back);
  const asked = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/research/profile-drafts", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { site_read_id: siteRead },
  });
  if (asked.error) return problemState(asked.error, "The AI could not start on your brand voice.");
  return { ok: "The AI is drafting your positioning, values and tone of voice. Its drafts wait for you on Brand guidelines." };
}
