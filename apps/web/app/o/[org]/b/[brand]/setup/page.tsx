import {
  AiBadge,
  Badge,
  Button,
  buttonVariants,
  ChipChoice,
  ChipInput,
  Field,
  HintBubble,
  InlineAlert,
  Input,
  Orbit,
  PictureChoice,
  QuestionCard,
  RangeChoice,
  ScanChecklist,
  Select,
  SiteLogo,
  StepBar,
  StepRail,
  Textarea,
} from "@mos/ui";
import { ArrowLeft, ArrowRight, Globe } from "lucide-react";
import Link from "next/link";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { ActionForm } from "@/components/action-form";
import { AdAccountFields } from "@/components/ad-account-fields";
import { ConnectTiles } from "@/components/connect-tiles";
import { Art } from "@/components/art";
import { ChannelLogo, hasChannelLogo } from "@/components/channel-logo";
import { LeaveLink, UnsavedGuard } from "@/components/leave-link";
import { PollRefresh } from "@/components/poll-refresh";
import { WebsiteScanReview } from "@/components/website-scan";
import { api, data, ownRoles } from "@/lib/api";
import { GOAL_ART, STEP_ART, type ArtName } from "@/lib/art";
import { brandTimeZone } from "@/lib/brand-time";
import { can, rightsIn, roleIn, whoCan } from "@/lib/roles";
import { languageNames } from "@/lib/company-profile";
import { platformLabel, platformLogo, statusLabel, statusTone } from "@/lib/integrations";
import { notWrittenNotice } from "@/lib/languages";
import { SITE_NAME } from "@/lib/site";
import { CATEGORIES, human } from "@/lib/objectives";
import {
  BUSINESS_MODELS,
  lookNotNeeded,
  setupCountries,
  QUICK_GOALS,
  STEPS,
  type StepKey,
  adAccountShown,
  adPlatformLabel,
  competitorLogoPath,
  logoSourcesOf,
  nextStep,
  previousStep,
  setupProgress,
  stepOf,
} from "@/lib/onboarding";
import {
  CHANNEL_PICKS,
  LANGUAGE_PICKS,
  type Filled,
  MODEL_PICTURE,
  aiDrafting,
  businessPrefill,
  competitorIdeas,
  filledBy,
  flagOf,
  instagramPrefill,
  readingStart,
  spendChoice,
  suggestedGoals,
} from "@/lib/setup-prefill";
import { readFailure, readProgress, scanState } from "@/lib/website-scan";

import { addAdAccount, addCompetitor, removeAdAccount, removeCompetitor, saveBusiness, saveGoals, startSetup } from "./actions";

type Params = { org: string; brand: string };

/** A hand-written line from the AI team under each step. */
const HINT: Record<Exclude<StepKey, "done">, string> = {
  start: "About a minute. We only read public pages.",
  business: "Filled in from your site. Just fix what's off.",
  website: "Tick what looks like you.",
  goals: "Pick two or three. Dream big.",
  competitors: "Two or three is plenty.",
  ads: "Only account numbers. Never a password.",
  accounts: "You sign in on each platform's own page.",
};

/** The competitors step's add form: its Continue button sends it too (`form` attribute). */
const COMPETITOR_FORM = "setup-add-competitor";

/** The business step's line when no website was read, so nothing was filled in. */
const HINT_BLANK = "A few quick answers. Change them any time.";

/** The pictures circling the scan, in the gold and emerald 3D set. */
const ORBIT_ART: readonly ArtName[] = ["palette", "images", "package", "users", "target", "megaphone", "star", "search"];

/** A platform's official logo (Google Ads, Meta, Instagram…), or a plug for one with no logo of its own. */
function PlatformPicture({ platform, size }: { platform: string; size: number }) {
  const logo = platformLogo(platform);
  return hasChannelLogo(logo) ? <ChannelLogo channel={logo} size={size} /> : <Art name="plug" size={size} />;
}

function BackLink({ base, step }: { base: string; step: StepKey }) {
  const back = previousStep(step);
  return back ? (
    <LeaveLink href={`${base}?step=${back}`} className="inline-flex items-center gap-1 text-sm font-medium text-fg-muted hover:text-fg">
      <ArrowLeft aria-hidden="true" className="size-4" />
      Back
    </LeaveLink>
  ) : (
    <span />
  );
}

function SkipLink({ base, step }: { base: string; step: StepKey }) {
  return (
    <LeaveLink href={`${base}?step=${nextStep(step)}`} className="text-sm font-medium text-accent hover:underline">
      Skip for now
    </LeaveLink>
  );
}

/** The bar under a step whose saving happens inside it (lists that add one at a time). */
function ContinueBar({ base, step, hint, href }: { base: string; step: StepKey; hint: string; href?: string }) {
  return (
    <StepBar start={<BackLink base={base} step={step} />}>
      <HintBubble>{hint}</HintBubble>
      {/* Continue asks too when something typed here was not added yet (as Back and Skip do). */}
      <LeaveLink href={href ?? `${base}?step=${nextStep(step)}`} className={buttonVariants()}>
        Continue
        <ArrowRight aria-hidden="true" />
      </LeaveLink>
    </StepBar>
  );
}

function OrbitArt({ busy = false, centre = "sparkles" }: { busy?: boolean; centre?: ArtName }) {
  return (
    <Orbit
      busy={busy}
      centre={<Art name={centre} size={128} eager />}
      items={ORBIT_ART.map((name) => (
        <Art key={name} name={name} size={52} eager />
      ))}
    />
  );
}

export default async function Setup({
  params,
  searchParams,
}: {
  params: Promise<Params>;
  searchParams: Promise<{ step?: string; reading?: string; edit?: string; removed?: string; not_added?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const query = await searchParams;
  const step = stepOf(query.step);
  const brandBase = `/o/${org}/b/${brand}`;
  const base = `${brandBase}/setup`;
  const client = await api(`${base}?step=${step}`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [me, profile, objectives, competitors, accounts, markets, connectors, adAccounts, reads, scan, aiDraft, languageSetting, organization, brands] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r)),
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
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/research/business-drafts/latest", path).then((r) => r.data ?? null),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/languages", path).then((r) => r.data ?? null),
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } }).then((r) => r.data ?? []),
  ]);
  // A business with several brands sets each one up by its own name.
  const thisBrand = brands.length > 1 ? brands.find((b) => b.id === brand) : undefined;
  const read = reads[0] ?? null;
  const state = scanState(read, scan);
  // The AI team writing the answers from this read (never waited on for more than a few minutes).
  const aiWriting = aiDrafting(aiDraft, read?.id ?? null, new Date());
  const ai = aiDraft?.status === "proposed" ? (aiDraft.answers ?? null) : null;
  // The first step waits on the scan it started and the AI team's answers, then moves on to them.
  const waiting = step === "start" && query.reading === "1";
  // "Use a different address" on the reading screen opens the form again.
  const editing = step === "start" && query.edit === "1";
  if (waiting && state === "ready" && !aiWriting) redirect(`${base}?step=business`);
  // A scan of a site that is no longer the business's website fills in nothing.
  const site = profile?.content.website ?? null;
  const found = scan && scan.status === "scanned" && (!site || scan.domain === site) ? scan.found : null;

  const setup = setupProgress({ profile, objectives, competitors, adAccounts, accounts, scan, read });
  const lookSkip = lookNotNeeded({ profile, objectives, competitors, adAccounts, accounts, scan, read });
  // "/setup" with no step picks up where the person left off: the first step not done, else the summary.
  if (query.step === undefined && setup.next !== "start") redirect(`${base}?step=${setup.next}`);
  const left = setup.left;
  const stepState = new Map(setup.steps.map((s) => [s.key, s]));
  const info = STEPS.find((s) => s.key === step);
  const rail = (
    <StepRail
      title="Setup steps"
      note="About 3 minutes"
      steps={[
        ...STEPS.map((s) => ({
          key: s.key,
          // An optional step is not in the count beside the list, so it says so here.
          label: s.optional ? `${s.label} (optional)` : s.label,
          href: `${base}?step=${s.key}`,
          state: stepState.get(s.key)?.done ? ("done" as const) : ("todo" as const),
          current: s.key === step,
          art: <Art name={STEP_ART[s.key] ?? "sparkles"} size={20} small eager />,
        })),
      ]}
    />
  );

  // Languages and markets keeps the one list of languages; setup's chips start from it once it is set.
  const profileContent = profile?.content && languageSetting?.languages.length
    ? { ...profile.content, languages: languageNames(languageSetting.languages) }
    : profile?.content;
  const prefill = businessPrefill(profileContent, found, markets.map((m) => m.country), ai, organization.country);
  const countries = setupCountries(organization.country);
  // Instagram can be connected in the last step only once its real link is open.
  const instagramOpen = connectors.some((c) => c.platform === "instagram" && c.connectable && !c.simulated);
  const notAdded = notWrittenNotice(query.not_added);
  const instagram = instagramPrefill(profile?.content, found);
  const badge = (...fills: Filled<unknown>[]) => {
    const by = filledBy(...fills);
    return by === "ai" ? <AiBadge>Written by your AI team</AiBadge> : by === "site" ? <AiBadge /> : null;
  };
  // The business's own currency (Preferences), not the first country ticked.
  const currency = organization.default_currency;
  const { stops, index: spendAt } = spendChoice(currency, profile?.content.marketing_budget_summary);

  // Every step saves the business's details (company.write): without it the steps are not
  // offered, rather than ending in "Your role does not allow this" after the work is done.
  const mayEdit = can(rightsIn(me, org), "company.write");
  let body: ReactNode;
  if (!mayEdit) {
    const who = whoCan("company.write", { roles: await ownRoles(client, org), reader: roleIn(me, org) });
    body = (
      <QuestionCard title="Your role does not change the setup" art={<Art name="sprout" size={72} eager />} stacked>
        <InlineAlert tone="info" title={`${who} set up the business.`}>
          The steps on the left show how far the setup has come. What is filled in so far is on Company and the pages it
          links to.
        </InlineAlert>
        <StepBar flat>
          <Button asChild>
            <Link href={`${brandBase}/home`}>Go to Home</Link>
          </Button>
        </StepBar>
      </QuestionCard>
    );
  } else if (step === "start" && !editing && (waiting || (state === "reading" && !stepState.get("business")?.done))) {
    // Reading the website: the orbit spins while each part of the scan ticks off.
    const reading = state === "reading" && read?.status !== "read";
    const scanning = state === "reading" && read?.status === "read";
    // Nothing is ticked until a page came back; an unreachable site is retried for minutes, and the screen says so.
    const reached = readingStart(read, new Date());
    const where = read?.domain ?? profile?.content.website ?? "your website";
    body =
      state === "failed" || state === "unreadable" ? (
        <QuestionCard title="We couldn't read your website" art={<Art name="globe" size={72} eager />} stacked>
          <InlineAlert tone="warning" title={state === "failed" ? readFailure(read?.reason ?? null) : "Its pages need JavaScript to show their content, which we don't run."}>
            You can fill in the next steps yourself in a couple of minutes.
          </InlineAlert>
          <StepBar
            flat
            start={
              <Link href={`${base}?step=start&edit=1`} className="text-sm font-medium text-fg-muted hover:text-fg">
                Try another address
              </Link>
            }
          >
            <Button asChild>
              <Link href={`${base}?step=business`}>
                Fill it in myself
                <ArrowRight aria-hidden="true" />
              </Link>
            </Button>
          </StepBar>
        </QuestionCard>
      ) : (
        <QuestionCard
          title={`Reading ${where}`}
          hint={
            reached.slow
              ? `Still trying to reach ${where}. A site that is slow to answer can take several minutes. You don't need to wait: carry on and we'll fill in what we find.`
              : "Your AI team is reading your pages and filling in your setup. This usually takes a minute or two."
          }
          stacked
          aria-live="polite"
        >
          <PollRefresh seconds={3} />
          <div className="grid items-center gap-8 md:grid-cols-[minmax(0,1fr)_auto] lg:grid-cols-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_auto]">
            <ScanChecklist
              label="What your AI team is doing"
              items={[
                reached.found
                  ? { label: "Found your website", state: "done" }
                  : { label: reached.slow ? `Still trying to reach ${where}` : `Reaching ${where}`, state: "working" },
                {
                  label: read ? readProgress(read) : "Looking for your pages",
                  state: !reached.found ? "waiting" : reading ? "working" : "done",
                },
                { label: "Picking out your name, colours, logo and products", state: scanning ? "working" : reading ? "waiting" : "done" },
                { label: "Filling in your answers", state: aiWriting && state === "ready" ? "working" : "waiting" },
              ]}
            />
            <OrbitArt busy centre="globe" />
          </div>
          <StepBar
            flat
            start={
              <>
                <Link href={`${base}?step=start&edit=1`} className="text-sm font-medium text-fg-muted hover:text-fg">
                  Use a different address
                </Link>
                <span className="text-[0.8125rem] text-fg-muted">This page moves on by itself.</span>
              </>
            }
          >
            <Link href={`${base}?step=business`} className="text-sm font-medium text-accent hover:underline">
              Don&apos;t wait, carry on
            </Link>
          </StepBar>
        </QuestionCard>
      );
  } else if (step === "start") {
    body = (
      <QuestionCard
        title="Where can we find you online?"
        hint="Give us your website and Instagram page. Your AI team reads them and fills in every next step. You just check and edit."
        art={<Art name="sparkles" size={72} eager />}
        stacked
      >
        <ActionForm
          action={startSetup.bind(null, org, brand)}
          submitLabel="Read and fill in for me"
          pendingLabel="Starting…"
          bar={{ start: <SkipLink base={base} step="start" />, flat: true }}
        >
          <div className="grid grid-cols-[minmax(0,1fr)] items-center gap-8 md:grid-cols-[minmax(0,1fr)_auto] lg:grid-cols-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_auto]">
            <div className="flex min-w-0 flex-col gap-4">
              <label className="mos-hero-input flex items-center gap-3">
                <Globe aria-hidden="true" className="size-5 shrink-0 text-fg-muted" />
                <span className="sr-only">Your website</span>
                <input
                  name="website"
                  placeholder="yourwebsite.com"
                  defaultValue={profile?.content.website ?? ""}
                  maxLength={300}
                  autoComplete="url"
                  inputMode="url"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                />
              </label>
              <label className="mos-hero-input flex items-center gap-3">
                <ChannelLogo channel="instagram" size={20} className="shrink-0" />
                <span className="sr-only">Your Instagram page</span>
                <input
                  name="instagram"
                  placeholder="yourinstagram"
                  defaultValue={instagram.value}
                  maxLength={100}
                  autoComplete="off"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  enterKeyHint="go"
                />
              </label>
              <label className="mos-chip self-start">
                {/* Never ticked for the person: a changed address needs a fresh yes. The saved site was confirmed already, so it needs none. */}
                <input type="checkbox" name="confirm_website" />
                <span aria-hidden="true" className="mos-chip-box" />
                This is our own website, and the AI may read it
              </label>
              <p className="text-[0.8125rem] text-fg-muted">
                We read public pages only and follow your site&apos;s robots.txt file. Your Instagram username is saved so your AI team
                knows where you post;{" "}
                {instagramOpen
                  ? "your posts are read only after you connect Instagram in the last step."
                  : "your posts are read only once you connect Instagram, which opens soon."}
              </p>
            </div>
            <div className="hidden md:block lg:hidden xl:block">
              <OrbitArt />
            </div>
          </div>
        </ActionForm>
      </QuestionCard>
    );
  } else if (step === "business") {
    const models = prefill.business_models;
    body = (
      <ActionForm
        action={saveBusiness.bind(null, org, brand)}
        submitLabel="Save and continue"
        className="flex flex-col gap-6"
        bar={{
          start: <BackLink base={base} step="business" />,
          end: (
            <>
              <HintBubble>{found || ai ? HINT.business : HINT_BLANK}</HintBubble>
              <SkipLink base={base} step="business" />
            </>
          ),
        }}
      >
        {found ? null : site && state === "reading" ? (
          <InlineAlert tone="info" title={`Still reading ${site}`}>
            Answer below yourself, or come back in a few minutes and we&apos;ll have filled in what we found.
          </InlineAlert>
        ) : site && (state === "failed" || state === "unreadable") ? (
          <InlineAlert tone="info" title={`We couldn't read ${site}`}>
            Answer below yourself. It takes a couple of minutes. You can{" "}
            <Link className="font-medium underline" href={`${base}?step=start&edit=1`}>
              try another address
            </Link>{" "}
            any time.
          </InlineAlert>
        ) : site ? null : (
          <InlineAlert tone="info" title="Nothing read from a website yet">
            Give us your website on{" "}
            <Link className="font-medium underline" href={`${base}?step=start`}>
              Start here
            </Link>{" "}
            and we&apos;ll fill this in for you, or answer below yourself.
          </InlineAlert>
        )}
        <QuestionCard
          title="What kind of business are you?"
          art={<Art name="building" size={72} eager />}
          badge={badge(prefill.business_category, prefill.industry)}
          stacked
        >
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-2">
            <Field id="business_category" label="What kind of business is it?" hint="e.g. online travel agency, bakery">
              <Input id="business_category" name="business_category" defaultValue={prefill.business_category.value} maxLength={200} required />
            </Field>
            <Field id="industry" label="Industry" hint="e.g. travel, food, fashion">
              <Input id="industry" name="industry" defaultValue={prefill.industry.value} maxLength={200} />
            </Field>
          </div>
        </QuestionCard>

        <QuestionCard
          title="What do you sell?"
          hint={found?.products.length ? `We found ${found.products.length} ${found.products.length === 1 ? "product" : "products"} on your site. You can keep them on the next step.` : "A sentence or two is enough."}
          art={<Art name="package" size={72} />}
          badge={badge(prefill.products_and_services_summary, prefill.unique_selling_propositions)}
        >
          <Field id="products_and_services_summary" label="Your products and services">
            <Textarea
              id="products_and_services_summary"
              name="products_and_services_summary"
              defaultValue={prefill.products_and_services_summary.value}
              maxLength={4000}
              required
            />
          </Field>
          {found?.products.length ? (
            <ul className="mos-chips" aria-label="Products on your site">
              {found.products.slice(0, 8).map((p) => (
                <li key={p.key} className="mos-chip" data-on="">
                  {p.name}
                </li>
              ))}
              {found.products.length > 8 ? <li className="mos-chip">+{found.products.length - 8} more</li> : null}
            </ul>
          ) : null}
        </QuestionCard>

        <QuestionCard title="Who buys from you?" hint="Pick all that fit." art={<Art name="users" size={72} />} badge={badge(models)}>
          <PictureChoice
            name="business_models"
            legend="Who do you sell to?"
            hideLegend
            multiple
            defaultValue={models.value}
            options={BUSINESS_MODELS.map((m) => ({
              value: m,
              label: MODEL_PICTURE[m].label,
              hint: MODEL_PICTURE[m].hint,
              glow: MODEL_PICTURE[m].glow,
              icon: <Art name={MODEL_PICTURE[m].art} size={64} />,
            }))}
          />
        </QuestionCard>

        <QuestionCard
          title="Where are your customers?"
          hint={
            <>
              Add other countries, or stop selling in one, on{" "}
              <Link className="text-accent hover:underline" href={`${brandBase}/languages`}>
                Languages and markets
              </Link>
              .
            </>
          }
          art={<Art name="globe" size={72} />}
          badge={badge(prefill.countries)}
        >
          <ChipChoice
            name="countries"
            legend="Which countries do you sell in?"
            hideLegend
            defaultValue={prefill.countries.value}
            options={countries.map((c) => ({
              value: c.code,
              label: c.name,
              emoji: flagOf(c.code),
              disabled: markets.some((m) => m.country === c.code),
            }))}
          />
        </QuestionCard>

        <QuestionCard
          title="How do customers reach you?"
          art={<Art name="messages-square" size={72} />}
          badge={badge(prefill.languages, prefill.sales_channels)}
        >
          <ChipInput
            name="sales_channels"
            legend="Where do people buy from you?"
            defaultValues={prefill.sales_channels.value}
            suggestions={CHANNEL_PICKS}
            addLabel="Add another"
          />
          <ChipInput
            name="languages"
            legend="Languages you speak to customers in"
            defaultValues={prefill.languages.value}
            suggestions={LANGUAGE_PICKS}
            addLabel="Add a language"
          />
        </QuestionCard>

        <QuestionCard title="What makes you special?" hint="Optional, but your AI team writes better with it." art={<Art name="star" size={72} />}>
          <ChipInput
            name="unique_selling_propositions"
            legend="Why do customers pick you?"
            defaultValues={prefill.unique_selling_propositions.value}
            suggestions={found?.tagline ? [found.tagline.text.slice(0, 100)] : []}
            addLabel="Add a reason"
            placeholder="e.g. Best prices on Gulf flights"
            maxLength={200}
          />
          <RangeChoice
            name="marketing_budget_summary"
            label="Roughly what do you spend on marketing each month?"
            stops={stops}
            defaultIndex={spendAt}
          />
          <p className="-mt-2 text-[0.8125rem] text-fg-muted">Just a rough idea. Spending limits are set separately, on Budgets.</p>
        </QuestionCard>
      </ActionForm>
    );
  } else if (step === "website") {
    body = (
      <div className="flex flex-col gap-6">
        <QuestionCard title="Your look" hint={info?.intro} art={<Art name="palette" size={72} eager />} stacked>
          <WebsiteScanReview org={org} brand={brand} back={`${base}?step=website`} read={read} scan={scan} timeZone={await brandTimeZone(org, brand)} website={profile?.content.website} />
        </QuestionCard>
        <ContinueBar
          base={base}
          step="website"
          hint={state === "failed" || state === "unreadable" ? "Carry on. You can add your look later." : state === "none" ? "Read your site, or carry on." : HINT.website}
        />
      </div>
    );
  } else if (step === "goals") {
    // Suggestions come only from a website read (or the AI team's answers from one), so with
    // nothing read nothing is ticked and the hint never claims the site was read.
    const suggested = objectives.length ? [] : suggestedGoals(found, prefill.business_models.value, ai);
    body = (
      <ActionForm
        action={saveGoals.bind(null, org, brand)}
        submitLabel="Save and continue"
        className="flex flex-col gap-6"
        bar={{
          start: <BackLink base={base} step="goals" />,
          end: (
            <>
              <HintBubble>{HINT.goals}</HintBubble>
              <SkipLink base={base} step="goals" />
            </>
          ),
        }}
      >
        <QuestionCard
          title="What would make this a great year?"
          hint={
            suggested.length
              ? ai?.goals.length
                ? "Your AI team picked these from what your website shows. Change them freely."
                : "We picked a few from what your website shows. Change them freely."
              : info?.intro
          }
          art={<Art name="target" size={72} eager />}
          badge={suggested.length ? <AiBadge>{ai?.goals.length ? "Picked by your AI team" : "Suggested for you"}</AiBadge> : null}
          stacked
        >
          <PictureChoice
            name="goals"
            legend="What should marketing do for you?"
            hideLegend
            multiple
            round
            defaultValue={[...objectives.map((o) => o.name), ...suggested]}
            options={QUICK_GOALS.map((g) => {
              const saved = objectives.some((o) => o.name.toLowerCase() === g.name.toLowerCase());
              return {
                value: g.name,
                label: g.name,
                icon: <Art name={GOAL_ART[g.name] ?? "sparkles"} size={64} />,
                disabled: saved,
                badge: saved ? <Badge tone="success">Saved</Badge> : undefined,
              };
            })}
          />
          {objectives.some((o) => !QUICK_GOALS.some((g) => g.name.toLowerCase() === o.name.toLowerCase())) ? (
            <div className="flex flex-col gap-2">
              <p className="text-[0.8125rem] font-medium">Your own goals, saved</p>
              <ul className="mos-chips" aria-label="Your own goals">
                {objectives
                  .filter((o) => !QUICK_GOALS.some((g) => g.name.toLowerCase() === o.name.toLowerCase()))
                  .map((o) => (
                    <li key={o.id} className="mos-chip" data-on="">
                      {o.name}
                    </li>
                  ))}
              </ul>
            </div>
          ) : null}
          {objectives.length ? (
            <p className="text-[0.8125rem] text-fg-muted">
              Saved goals are changed or removed on the{" "}
              <Link className="text-accent hover:underline" href={`${brandBase}/objectives`}>
                Goals
              </Link>{" "}
              page.
            </p>
          ) : null}
        </QuestionCard>
        <QuestionCard title="Something more specific?" hint="Optional. Exact targets can wait." art={<Art name="lightbulb" size={72} />}>
          <div className="grid grid-cols-[minmax(0,1fr)] gap-3 sm:grid-cols-[minmax(0,1fr)_12rem]">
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
          <p className="text-[0.8125rem] text-fg-muted">
            Goals run for the next 12 months. The number that shows each one is working is set on the{" "}
            <Link className="text-accent hover:underline" href={`${brandBase}/objectives`}>
              Goals
            </Link>{" "}
            page.
          </p>
        </QuestionCard>
      </ActionForm>
    );
  } else if (step === "competitors") {
    const ideas = competitorIdeas(
      ai,
      competitors.map((c) => ({ name: c.name, website: c.domains[0] ?? null })),
    );
    body = (
      <div className="flex flex-col gap-6">
        <QuestionCard title="Who else do your customers look at?" hint={info?.intro} art={<Art name="binoculars" size={72} eager />} stacked>
          {ideas.length ? (
            <section aria-label="Ideas from your AI team" className="flex flex-col gap-3">
              <p className="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
                <AiBadge>Ideas from your AI team</AiBadge>
                From what it knows of your market. Add the ones that are right.
              </p>
              <ul className="flex flex-col divide-y divide-border">
                {ideas.map((idea) => (
                  <li key={idea.name} className="mos-list-row">
                    <SiteLogo sources={logoSourcesOf(idea.domain)} fallback={<Art name="sparkles" size={40} />} />
                    <div className="mos-list-row-main">
                      <p className="truncate font-semibold">{idea.name}</p>
                      <p className="line-clamp-2 text-[0.8125rem] text-fg-muted">{[idea.domain, idea.why].filter(Boolean).join(" · ")}</p>
                    </div>
                    <ActionForm
                      action={addCompetitor.bind(null, org, brand)}
                      submitLabel="Add"
                      pendingLabel="Adding…"
                      variant="secondary"
                      className="mos-list-row-actions"
                    >
                      <input type="hidden" name="name" value={idea.name} />
                      <input type="hidden" name="website" value={idea.domain ?? ""} />
                      <input type="hidden" name="notes" value={`Suggested by your AI team: ${idea.why}`} />
                    </ActionForm>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
          {competitors.length ? (
            <ul className="flex flex-col divide-y divide-border" aria-label="Your competitors">
              {competitors.map((c) => (
                <li key={c.id} className="mos-list-row">
                  <SiteLogo sources={logoSourcesOf(c.domains[0], competitorLogoPath(org, brand, c.id))} fallback={<Art name="binoculars" size={40} />} />
                  <div className="mos-list-row-main">
                    <p className="truncate font-semibold" title={c.name}>
                      {c.name}
                    </p>
                    <p className="truncate text-[0.8125rem] text-fg-muted">
                      {[...c.domains, ...(c.social_handles.instagram ? [`Instagram @${c.social_handles.instagram}`] : [])].join(" · ") ||
                        "No website given"}
                    </p>
                    {c.notes ? <p className="line-clamp-2 text-[0.8125rem] text-fg-muted">{c.notes}</p> : null}
                  </div>
                  <div className="mos-list-row-actions">
                    <Link className="text-sm font-medium text-accent hover:underline" href={`${brandBase}/competitors`}>
                      Change
                    </Link>
                    <ActionForm
                      action={removeCompetitor.bind(null, org, brand, c.id)}
                      submitLabel="Remove"
                      pendingLabel="Removing…"
                      variant="secondary"
                      className="flex items-center gap-2"
                    />
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-fg-muted">No competitors yet. Most businesses name two or three, and that&apos;s plenty.</p>
          )}
          <ActionForm
            id={COMPETITOR_FORM}
            key={query.removed ?? ""}
            action={addCompetitor.bind(null, org, brand)}
            submitLabel="Add competitor"
            resetOnSuccess
            variant="secondary"
          >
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
        </QuestionCard>
        {/* Continue sends the add form too: a competitor typed in but not yet added is added
            on the way (it used to be thrown away). With nothing typed it just moves on. */}
        <StepBar start={<BackLink base={base} step="competitors" />}>
          <HintBubble>{HINT.competitors}</HintBubble>
          <Button type="submit" form={COMPETITOR_FORM} name="then" value="continue" formNoValidate>
            Continue
            <ArrowRight aria-hidden="true" />
          </Button>
        </StepBar>
      </div>
    );
  } else if (step === "ads") {
    body = (
      <div className="flex flex-col gap-6">
        <QuestionCard title="Do you run ads?" hint={info?.intro} art={<Art name="megaphone" size={72} eager />} stacked>
          {adAccounts.length ? (
            <ul className="flex flex-col divide-y divide-border" aria-label="Your ad accounts">
              {adAccounts.map((a) => (
                <li key={a.id} className="mos-list-row">
                  <PlatformPicture platform={a.platform} size={40} />
                  <div className="mos-list-row-main">
                    <p className="font-semibold">
                      {adPlatformLabel(a.platform)} {adAccountShown(a.platform, a.account_ref)}
                    </p>
                    <p className="text-[0.8125rem] text-fg-muted">
                      {[a.display_name, a.manager_ref ? `under ${adAccountShown(a.platform, a.manager_ref)}` : null, a.currency, "waiting to be connected"]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </div>
                  <ActionForm
                    action={removeAdAccount.bind(null, org, brand, a.id)}
                    submitLabel="Remove"
                    pendingLabel="Removing…"
                    variant="secondary"
                    className="mos-list-row-actions"
                  />
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-fg-muted">No ad accounts yet. Skip this step if you don&apos;t run ads.</p>
          )}
          <ActionForm action={addAdAccount.bind(null, org, brand)} submitLabel="Add ad account" resetOnSuccess variant="secondary">
            <AdAccountFields
              icons={{
                meta_ads: <PlatformPicture platform="meta_ads" size={56} />,
                google_ads: <PlatformPicture platform="google_ads" size={56} />,
              }}
              currency={currency}
            />
          </ActionForm>
          <p className="text-[0.8125rem] text-fg-muted">
            These accounts connect once Meta and Google have approved {SITE_NAME}&apos;s ads access. You don&apos;t need to do
            anything for that. Spending limits are set on the{" "}
            <Link className="text-accent hover:underline" href={`${brandBase}/budgets`}>
              Budgets
            </Link>{" "}
            page.
          </p>
        </QuestionCard>
        <ContinueBar base={base} step="ads" hint={HINT.ads} />
      </div>
    );
  } else if (step === "accounts") {
    body = (
      <div className="flex flex-col gap-6">
        <QuestionCard title="Connect your accounts" hint={info?.intro} art={<Art name="plug" size={72} eager />} stacked>
          {accounts.length ? (
            <ul className="mos-chips" aria-label="Connected accounts">
              {accounts.map((a) => (
                <li key={a.id} className="mos-chip" data-on="">
                  <span className="font-medium">{a.display_name}</span>
                  <span className="text-fg-muted">{platformLabel(a.platform)}</span>
                  <Badge tone={statusTone(a.status)}>{statusLabel(a.status)}</Badge>
                  {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                </li>
              ))}
            </ul>
          ) : null}
          <ConnectTiles
            org={org}
            brand={brand}
            connectors={connectors}
            connected={
              new Map(
                Object.entries(
                  accounts.reduce<Record<string, number>>((n, a) => {
                    if (a.status === "connected") n[a.platform] = (n[a.platform] ?? 0) + 1;
                    return n;
                  }, {}),
                ),
              )
            }
            returnTo={`${base}?step=accounts`}
          />
          <p className="text-[0.8125rem] text-fg-muted">
            Email sending, practice accounts and platforms connected by an account ID are on the{" "}
            <Link className="text-accent hover:underline" href={`${brandBase}/integrations`}>
              Connected accounts
            </Link>{" "}
            page. You can disconnect any account there at any time.
          </p>
        </QuestionCard>
        <ContinueBar base={base} step="accounts" hint={HINT.accounts} href={`${base}?step=done`} />
      </div>
    );
  } else {
    body = (
      <QuestionCard
        role="region"
        aria-label="Setup summary"
        title={left === 0 ? "You're all set" : setup.started ? "Nearly there" : "Let's get you set up"}
        hint={
          left === 0
            ? "Your AI team now knows your business, your goals and who you compete with. Let's grow."
            : setup.started
              ? "Great start. Finish the steps you skipped whenever you like."
              : "Every step was skipped so far. Each one takes about a minute, and you can do them in any order."
        }
        stacked
      >
        <div className="grid grid-cols-[minmax(0,1fr)] items-center gap-8 md:grid-cols-[minmax(0,1fr)_auto] lg:grid-cols-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_auto]">
          <ul className="flex flex-col divide-y divide-border">
            {setup.steps.map((s) => (
              <li key={s.key} className="flex items-center justify-between gap-3 py-2 text-sm">
                <span className="flex items-center gap-2.5">
                  <Art name={STEP_ART[s.key] ?? "sparkles"} size={28} small />
                  {s.label}
                </span>
                {s.state === "done" ? (
                  <Badge tone="success">Done</Badge>
                ) : s.state === "not_needed" ? (
                  <Badge>{lookSkip === "unreadable" ? "Skipped: we couldn't read your website" : "Not needed: no website"}</Badge>
                ) : (
                  <Link className="font-medium text-accent hover:underline" href={`${base}?step=${s.key}`}>
                    {s.state === "optional" ? "Optional: add if you run ads" : "Finish this step"}
                  </Link>
                )}
              </li>
            ))}
          </ul>
          <div className="hidden md:block lg:hidden xl:block">
            <OrbitArt centre={left === 0 ? "party-popper" : "rocket"} />
          </div>
        </div>
        <p className="text-[0.8125rem] font-medium">When you have a few more minutes</p>
        <ul className="-mt-3 list-disc pl-5 text-sm text-fg-muted">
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
        </ul>
        <StepBar flat start={<BackLink base={base} step="done" />}>
          <HintBubble>{left === 0 ? "Let's grow!" : "You can come back any time."}</HintBubble>
          <Button asChild>
            <Link href={`${brandBase}/home`}>Go to Home</Link>
          </Button>
        </StepBar>
      </QuestionCard>
    );
  }

  return (
    <div className="mx-auto grid w-full max-w-6xl grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[16rem_minmax(0,1fr)]">
      <aside className="lg:sticky lg:top-20 lg:row-span-2 lg:self-start">{rail}</aside>
      <div className="min-w-0 max-lg:-order-1">
        <header className="flex flex-col gap-2">
          <h1 className="mos-premium text-[2.4rem] leading-tight text-fg sm:text-5xl">
            {thisBrand ? `Set up ${thisBrand.name}` : "Set up your business"} <span className="mos-hand">in 3 minutes</span>
          </h1>
          <p className="text-[0.9375rem] text-fg-muted">
            {left === 0
              ? "Every step is done. Come back any time to change an answer."
              : `${left} of ${setup.total} short steps left, plus one optional. Each one saves as you go, so you can stop any time and pick up where you left off.`}
          </p>
        </header>
        {notAdded ? (
          <div className="mt-4">
            <InlineAlert tone="info" title={notAdded} />
          </div>
        ) : null}
      </div>
      <div className="min-w-0">{body}</div>
      {/* Back, Skip and leaving the page ask first when this step has answers not saved yet. */}
      <UnsavedGuard key={`${step}${editing ? "-edit" : ""}`} />
    </div>
  );
}
