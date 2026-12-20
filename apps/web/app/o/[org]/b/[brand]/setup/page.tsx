import { Badge, Button, Card, Disclosure, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { ArrowLeft, ArrowRight, Check } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { WebsiteScanReview } from "@/components/website-scan";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { GOAL_ART, STEP_ART } from "@/lib/art";
import { platformLabel, providerLabel, statusLabel, statusTone } from "@/lib/integrations";
import { CATEGORIES, human } from "@/lib/objectives";
import {
  AD_PLATFORMS,
  BUSINESS_MODEL_LABEL,
  BUSINESS_MODELS,
  COUNTRIES,
  QUICK_GOALS,
  STEPS,
  type Progress,
  type StepKey,
  adAccountShown,
  adPlatformLabel,
  nextStep,
  previousStep,
  progressOf,
  stepOf,
  stepsLeft,
} from "@/lib/onboarding";

import { startSignIn } from "../integrations/actions";
import { addAdAccount, addCompetitor, removeAdAccount, removeCompetitor, saveBusiness, saveGoals } from "./actions";

type Params = { org: string; brand: string };

function Stepper({ base, current, progress }: { base: string; current: StepKey; progress: Progress }) {
  return (
    <nav aria-label="Setup steps" className="mb-6">
      <ol className="flex flex-wrap gap-2">
        {STEPS.map((s) => {
          const here = s.key === current;
          const done = progress[s.key];
          return (
            <li key={s.key}>
              <Link
                href={`${base}?step=${s.key}`}
                aria-current={here ? "step" : undefined}
                className={`flex items-center gap-2 rounded-full border px-3 py-1.5 text-[13px] ${
                  here ? "border-accent bg-accent/10 font-medium text-fg" : "border-border text-fg-muted hover:text-fg"
                }`}
              >
                {done ? (
                  <span aria-hidden="true" className="flex size-5 items-center justify-center rounded-full bg-success text-surface">
                    <Check className="size-3" />
                  </span>
                ) : (
                  <Art name={STEP_ART[s.key] ?? "sparkles"} size={26} eager className="size-6.5" />
                )}
                {s.label}
                {done ? <span className="sr-only">(done)</span> : null}
              </Link>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Back and "skip for now" under each step; saving moves on by itself. */
function StepFooter({ base, step }: { base: string; step: StepKey }) {
  const back = previousStep(step);
  return (
    <div className="mt-6 flex flex-wrap items-center justify-between gap-3 text-sm">
      {back ? (
        <Link href={`${base}?step=${back}`} className="inline-flex items-center gap-1 text-fg-muted hover:text-fg">
          <ArrowLeft aria-hidden="true" className="size-4" />
          Back
        </Link>
      ) : (
        <span />
      )}
      <Link href={`${base}?step=${nextStep(step)}`} className="font-medium text-accent hover:underline">
        Skip for now
      </Link>
    </div>
  );
}

export default async function Setup({
  params,
  searchParams,
}: {
  params: Promise<Params>;
  searchParams: Promise<{ step?: string }>;
}) {
  const { org, brand } = await params;
  const step = stepOf((await searchParams).step);
  const brandBase = `/o/${org}/b/${brand}`;
  const base = `${brandBase}/setup`;
  const client = await api(`${base}?step=${step}`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [profile, objectives, competitors, accounts, markets, connectors, adAccounts, reads, scan] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/profile", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/competitors", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/markets", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/connectors", { params: { path: { org_id: org } } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/ad-account-details", path).then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/site-reads", { params: { ...path.params, query: { limit: 1 } } })
      .then((r) => r.data ?? []),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/brand-scans/latest", path).then((r) => r.data ?? null),
  ]);
  const progress = progressOf({ profile, objectives, competitors, adAccounts, accounts, scan });
  const left = stepsLeft(progress);
  const info = STEPS.find((s) => s.key === step);

  return (
    <div className="mx-auto w-full max-w-3xl">
      <PageHeader
        title="Set up your business"
        description={
          left === 0
            ? "Every step is done. Come back any time to change an answer."
            : `${left} of ${STEPS.length} short steps left. Each one saves as you go, so you can stop any time and pick up where you left off.`
        }
      />
      <Stepper base={base} current={step} progress={progress} />

      {info ? (
        <Card role="region" aria-label={info.label}>
          <div className="mb-6 flex items-center gap-4">
            <Art name={STEP_ART[info.key] ?? "sparkles"} size={88} eager className="art-float size-22 shrink-0 drop-shadow-lg" />
            <div className="min-w-0">
              <h2 className="text-lg font-semibold">{info.label}</h2>
              <p className="text-sm text-fg-muted">{info.intro}</p>
            </div>
          </div>

          {step === "business" ? (
            <ActionForm action={saveBusiness.bind(null, org, brand)} submitLabel="Save and continue">
              <div className="grid gap-4 md:grid-cols-2">
                <Field id="business_category" label="What kind of business is it?" hint="e.g. online travel agency, bakery">
                  <Input
                    id="business_category"
                    name="business_category"
                    defaultValue={profile?.content.business_category ?? ""}
                    maxLength={200}
                    required
                  />
                </Field>
                <Field id="industry" label="Industry" hint="e.g. travel, food, fashion">
                  <Input id="industry" name="industry" defaultValue={profile?.content.industry ?? ""} maxLength={200} />
                </Field>
              </div>
              <Field id="products_and_services_summary" label="What do you sell?" hint="A sentence or two is enough.">
                <Textarea
                  id="products_and_services_summary"
                  name="products_and_services_summary"
                  defaultValue={profile?.content.products_and_services_summary ?? ""}
                  maxLength={4000}
                  required
                />
              </Field>
              <fieldset>
                <legend className="mb-1.5 text-[13px] font-medium">Who do you sell to?</legend>
                <div className="flex flex-wrap gap-4">
                  {BUSINESS_MODELS.map((m) => (
                    <label key={m} className="flex items-center gap-1.5 text-sm">
                      <input
                        type="checkbox"
                        name="business_models"
                        value={m}
                        defaultChecked={profile?.content.business_models?.includes(m)}
                      />
                      {BUSINESS_MODEL_LABEL[m]}
                    </label>
                  ))}
                </div>
              </fieldset>
              <fieldset>
                <legend className="mb-1.5 text-[13px] font-medium">Which countries do you sell in?</legend>
                <div className="grid gap-2 sm:grid-cols-3">
                  {COUNTRIES.map((c) => {
                    const added = markets.some((m) => m.country === c.code);
                    return (
                      <label key={c.code} className="flex items-center gap-1.5 text-sm">
                        <input
                          type="checkbox"
                          name="countries"
                          value={c.code}
                          defaultChecked={added || (markets.length === 0 && c.code === "IN")}
                          disabled={added}
                        />
                        {c.name}
                      </label>
                    );
                  })}
                </div>
                <p className="mt-1.5 text-[13px] text-fg-muted">
                  Other countries, and removing one, are on the{" "}
                  <Link className="text-accent hover:underline" href={`${brandBase}/catalog`}>
                    Products
                  </Link>{" "}
                  page.
                </p>
              </fieldset>
              <div className="grid gap-4 md:grid-cols-2">
                <Field id="sales_channels" label="Where do people buy from you?" hint="Separate with commas, e.g. website, app, shop">
                  <Input id="sales_channels" name="sales_channels" defaultValue={(profile?.content.sales_channels ?? []).join(", ")} />
                </Field>
                <Field id="languages" label="Languages you speak to customers in" hint="Separate with commas, e.g. English, Hindi">
                  <Input id="languages" name="languages" defaultValue={(profile?.content.languages ?? []).join(", ") || "English"} />
                </Field>
              </div>
              <Field
                id="website"
                label="Your website (optional)"
                hint="We read its public pages to find your colours, fonts, logo and products, and how you describe yourself."
              >
                <Input id="website" name="website" placeholder="example.com" maxLength={300} />
              </Field>
              <label className="-mt-2 flex items-center gap-1.5 text-sm">
                <input type="checkbox" name="confirm_website" />
                This is our own website, and the AI may read it
              </label>
              <Disclosure keepMounted label="More about you (optional)" openLabel="Fewer questions">
                <div className="flex flex-col gap-4">
                  <Field id="unique_selling_propositions" label="Why do customers pick you?" hint="One reason per line.">
                    <Textarea
                      id="unique_selling_propositions"
                      name="unique_selling_propositions"
                      defaultValue={(profile?.content.unique_selling_propositions ?? []).join("\n")}
                    />
                  </Field>
                  <Field
                    id="marketing_budget_summary"
                    label="Roughly what do you spend on marketing?"
                    hint="In your own words, e.g. about INR 2 lakh a month. Spending limits are set separately, on Budgets."
                  >
                    <Input
                      id="marketing_budget_summary"
                      name="marketing_budget_summary"
                      defaultValue={profile?.content.marketing_budget_summary ?? ""}
                      maxLength={1000}
                    />
                  </Field>
                </div>
              </Disclosure>
            </ActionForm>
          ) : null}

          {step === "website" ? (
            <WebsiteScanReview org={org} brand={brand} back={`${base}?step=website`} read={reads[0] ?? null} scan={scan} timeZone={await brandTimeZone(org, brand)} />
          ) : null}

          {step === "goals" ? (
            <>
              {objectives.length ? (
                <div className="mb-4">
                  <p className="mb-1.5 text-[13px] font-medium">Your goals so far</p>
                  <ul className="flex flex-wrap gap-2">
                    {objectives.map((o) => (
                      <li key={o.id}>
                        <Badge tone="success">{o.name}</Badge>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
              <ActionForm action={saveGoals.bind(null, org, brand)} submitLabel="Save and continue">
                <fieldset>
                  <legend className="mb-1.5 text-[13px] font-medium">What should marketing do for you?</legend>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {QUICK_GOALS.map((g) => {
                      const has = objectives.some((o) => o.name.toLowerCase() === g.name.toLowerCase());
                      return (
                        <label
                          key={g.name}
                          className="flex cursor-pointer items-center gap-3 rounded-lg border border-border p-3 text-sm transition-colors duration-150 hover:border-accent/40 hover:bg-accent-soft/40 has-checked:border-accent has-checked:bg-accent-soft/60"
                        >
                          <input type="checkbox" name="goals" value={g.name} defaultChecked={has} disabled={has} />
                          <Art name={GOAL_ART[g.name] ?? "sparkles"} size={48} className="size-12 shrink-0 drop-shadow-md" />
                          <span className="min-w-0">
                            <span className="font-medium">{g.name}</span>
                            <span className="block text-[13px] text-fg-muted">{g.hint}</span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                </fieldset>
                <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
                  <Field id="own_goal" label="Or write your own (optional)">
                    <Input id="own_goal" name="own_goal" maxLength={200} placeholder="e.g. Fill the Goa tours for December" />
                  </Field>
                  <Field id="own_category" label="Kind of goal">
                    <Select id="own_category" name="own_category" defaultValue="other">
                      {CATEGORIES.map((c) => (
                        <option key={c} value={c}>
                          {human(c)}
                        </option>
                      ))}
                    </Select>
                  </Field>
                </div>
                <p className="text-[13px] text-fg-muted">
                  Goals run for the next 12 months. The number that shows each one is working, and which matters most, are
                  set on the{" "}
                  <Link className="text-accent hover:underline" href={`${brandBase}/objectives`}>
                    Goals
                  </Link>{" "}
                  page.
                </p>
              </ActionForm>
            </>
          ) : null}

          {step === "competitors" ? (
            <div className="flex flex-col gap-5">
              {competitors.length ? (
                <ul className="flex flex-col divide-y divide-border rounded-md border border-border" aria-label="Your competitors">
                  {competitors.map((c) => (
                    <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                      <div>
                        <p className="font-medium">{c.name}</p>
                        <p className="text-[13px] text-fg-muted">
                          {[...c.domains, ...(c.social_handles.instagram ? [`Instagram @${c.social_handles.instagram}`] : [])].join(
                            " · ",
                          ) || "No website given"}
                        </p>
                      </div>
                      <ActionForm
                        action={removeCompetitor.bind(null, org, brand, c.id)}
                        submitLabel="Remove"
                        pendingLabel="Removing…"
                        variant="secondary"
                        className="flex items-center gap-2"
                      />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-fg-muted">No competitors yet. Most businesses name two or three, and that&apos;s plenty.</p>
              )}
              <ActionForm action={addCompetitor.bind(null, org, brand)} submitLabel="Add competitor" resetOnSuccess variant="secondary">
                <div className="grid gap-4 md:grid-cols-3">
                  <Field id="competitor_name" label="Name">
                    <Input id="competitor_name" name="name" required maxLength={200} />
                  </Field>
                  <Field id="competitor_website" label="Website (optional)">
                    <Input id="competitor_website" name="website" placeholder="example.com" maxLength={300} />
                  </Field>
                  <Field id="competitor_instagram" label="Instagram (optional)">
                    <Input id="competitor_instagram" name="instagram" placeholder="@example" maxLength={100} />
                  </Field>
                </div>
                <Field id="competitor_notes" label="What they do better or worse than you (optional)">
                  <Input id="competitor_notes" name="notes" maxLength={2000} />
                </Field>
              </ActionForm>
              <div>
                <Button asChild>
                  <Link href={`${base}?step=${nextStep("competitors")}`}>
                    Continue
                    <ArrowRight aria-hidden="true" />
                  </Link>
                </Button>
              </div>
            </div>
          ) : null}

          {step === "ads" ? (
            <div className="flex flex-col gap-5">
              {adAccounts.length ? (
                <ul className="flex flex-col divide-y divide-border rounded-md border border-border" aria-label="Your ad accounts">
                  {adAccounts.map((a) => (
                    <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                      <div>
                        <p className="font-medium">
                          {adPlatformLabel(a.platform)} {adAccountShown(a.platform, a.account_ref)}
                        </p>
                        <p className="text-[13px] text-fg-muted">
                          {[
                            a.display_name,
                            a.manager_ref ? `under ${adAccountShown(a.platform, a.manager_ref)}` : null,
                            a.currency,
                            "waiting to be connected",
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </p>
                      </div>
                      <ActionForm
                        action={removeAdAccount.bind(null, org, brand, a.id)}
                        submitLabel="Remove"
                        pendingLabel="Removing…"
                        variant="secondary"
                        className="flex items-center gap-2"
                      />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-fg-muted">No ad accounts yet. Skip this step if you don&apos;t run ads.</p>
              )}
              <ActionForm action={addAdAccount.bind(null, org, brand)} submitLabel="Add ad account" resetOnSuccess variant="secondary">
                <Field id="ad_platform" label="Where you advertise">
                  <Select id="ad_platform" name="platform" defaultValue="meta_ads">
                    {AD_PLATFORMS.map((p) => (
                      <option key={p.key} value={p.key}>
                        {p.label}
                      </option>
                    ))}
                  </Select>
                </Field>
                <div className="grid gap-4 md:grid-cols-2">
                  <Field id="ad_account_ref" label="Ad account ID" hint={AD_PLATFORMS.map((p) => p.account).join(" ")}>
                    <Input id="ad_account_ref" name="account_ref" required maxLength={40} placeholder="e.g. 123-456-7890" />
                  </Field>
                  <Field id="ad_manager_ref" label="Business or manager account ID (optional)" hint={AD_PLATFORMS.map((p) => p.manager).join(" ")}>
                    <Input id="ad_manager_ref" name="manager_ref" maxLength={40} />
                  </Field>
                  <Field id="ad_display_name" label="Name (optional)" hint="What you call it, e.g. Main ads account.">
                    <Input id="ad_display_name" name="display_name" maxLength={200} />
                  </Field>
                  <Field id="ad_currency" label="Currency the account pays in">
                    <Select id="ad_currency" name="currency" defaultValue="INR">
                      {[...new Set(COUNTRIES.map((c) => c.currency))].map((c) => (
                        <option key={c}>{c}</option>
                      ))}
                    </Select>
                  </Field>
                </div>
              </ActionForm>
              <p className="text-[13px] text-fg-muted">
                The accounts connect through Meta&apos;s and Google&apos;s own sign-in once this app&apos;s ads access is
                approved. That approval is a one-time setup by whoever runs this app, not something you do. Spending limits
                are set on the{" "}
                <Link className="text-accent hover:underline" href={`${brandBase}/budgets`}>
                  Budgets
                </Link>{" "}
                page.
              </p>
              <div>
                <Button asChild>
                  <Link href={`${base}?step=${nextStep("ads")}`}>
                    Continue
                    <ArrowRight aria-hidden="true" />
                  </Link>
                </Button>
              </div>
            </div>
          ) : null}

          {step === "accounts" ? (
            <div className="flex flex-col gap-5">
              {accounts.length ? (
                <ul className="flex flex-col gap-2" aria-label="Connected accounts">
                  {accounts.map((a) => (
                    <li key={a.id} className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-medium">{a.display_name}</span>
                      <span className="text-fg-muted">{platformLabel(a.platform)}</span>
                      <Badge tone={statusTone(a.status)}>{statusLabel(a.status)}</Badge>
                      {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                    </li>
                  ))}
                </ul>
              ) : null}
              <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
                {connectors
                  .filter((c) => c.sign_in)
                  .map((c) => (
                    <li key={c.platform} className="flex flex-wrap items-center justify-between gap-3 px-3 py-3">
                      <div>
                        <p className="font-medium">{platformLabel(c.platform)}</p>
                        <p className="text-[13px] text-fg-muted">
                          {c.connectable
                            ? `Sign in with ${providerLabel(c.sign_in!)}, then pick the accounts to connect.`
                            : `Not available yet: whoever runs this app has to set up ${providerLabel(c.sign_in!)} sign-in first.`}
                        </p>
                      </div>
                      {c.connectable ? (
                        <ActionForm
                          action={startSignIn.bind(null, org, brand, c.platform)}
                          submitLabel="Connect"
                          pendingLabel="Opening sign-in…"
                          variant="secondary"
                          className="flex items-center gap-2"
                        />
                      ) : (
                        <Badge>Not set up</Badge>
                      )}
                    </li>
                  ))}
              </ul>
              <p className="text-[13px] text-fg-muted">
                Email sending, practice accounts and platforms connected by an account ID are on the{" "}
                <Link className="text-accent hover:underline" href={`${brandBase}/integrations`}>
                  Connected accounts
                </Link>{" "}
                page. You can disconnect any account there at any time.
              </p>
              <div>
                <Button asChild>
                  <Link href={`${base}?step=done`}>
                    Continue
                    <ArrowRight aria-hidden="true" />
                  </Link>
                </Button>
              </div>
            </div>
          ) : null}

          <StepFooter base={base} step={step} />
        </Card>
      ) : (
        <Card role="region" aria-label="Setup summary">
          <div className="mb-5 flex items-center gap-4">
            <Art
              name={left === 0 ? "party-popper" : "rocket"}
              size={96}
              eager
              className="art-float size-24 shrink-0 drop-shadow-lg"
            />
            <div className="min-w-0">
              <h2 className="text-lg font-semibold">{left === 0 ? "You're all set" : "Nearly there"}</h2>
              <p className="text-sm text-fg-muted">
                {left === 0
                  ? "Your AI team now knows your business, your goals and who you compete with. Let's grow."
                  : "Great start. Finish the steps you skipped whenever you like."}
              </p>
            </div>
          </div>
          <ul className="mb-5 flex flex-col gap-2">
            {STEPS.map((s) => (
              <li key={s.key} className="flex items-center justify-between gap-3 text-sm">
                <span>{s.label}</span>
                {progress[s.key] ? (
                  <Badge tone="success">Done</Badge>
                ) : (
                  <Link className="font-medium text-accent hover:underline" href={`${base}?step=${s.key}`}>
                    Finish this step
                  </Link>
                )}
              </li>
            ))}
          </ul>
          <p className="mb-1.5 text-[13px] font-medium">When you have a few more minutes</p>
          <ul className="mb-5 list-disc pl-5 text-sm text-fg-muted">
            <li>
              <Link className="text-accent hover:underline" href={`${brandBase}/guidelines`}>
                Brand guidelines
              </Link>
              : your tone of voice and the words to use or avoid.
            </li>
            <li>
              <Link className="text-accent hover:underline" href={`${brandBase}/knowledge`}>
                What the AI knows about you
              </Link>
              : upload brochures, price lists or FAQs it may quote.
            </li>
            <li>
              <Link className="text-accent hover:underline" href={`${brandBase}/objectives`}>
                Goals
              </Link>
              : the number that shows each goal is working.
            </li>
          </ul>
          <div className="flex flex-wrap items-center gap-4">
            <Button asChild>
              <Link href={`${brandBase}/home`}>Go to Home</Link>
            </Button>
            <Link href={`${base}?step=${previousStep("done")}`} className="text-sm text-fg-muted hover:text-fg">
              Back
            </Link>
          </div>
        </Card>
      )}
    </div>
  );
}
