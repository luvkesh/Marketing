import "./landing.css";
import "@mos/ui/css/landing-story.css";
import "@mos/ui/css/landing-motion.css";
import "@mos/ui/css/landing-explainer.css";
import "@mos/ui/css/landing-tiles.css";

import { InlineAlert } from "@mos/ui";
import { ArrowRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { BrandGlyph, BrandLogo } from "@/components/brand-mark";
import { Icon3D } from "@/components/landing-art";
import { ControlDemo, FeatureDemo, MarketsDemo, StoryDemo } from "@/components/landing-demos";
import { Explainer } from "@/components/landing-explainer";
import { PricingSection } from "@/components/landing-pricing";
import { DayBand, PowersGrid, TeamBand, TeamOrbit } from "@/components/landing-showcase";
import { HubSection, ProblemSection, ProofSection } from "@/components/landing-story";
import { EXPLAIN } from "@/lib/site-explainers";
import { OUTCOMES } from "@/lib/site-showcase";
import { JOURNEY, type JourneyStep } from "@/lib/site-story";
import { LandingMenu } from "@/components/landing-menu";
import { LandingTheme } from "@/components/landing-theme";
import { LandingTour } from "@/components/landing-tour";
import { LandingVideo } from "@/components/landing-video";
import { SignInLink } from "@/components/sign-in";
import { readSession } from "@/lib/auth";
import { config } from "@/lib/config";
import { preferences } from "@/lib/preferences-server";
import {
  FAQS,
  SITE_DESCRIPTION,
  SITE_NAME,
  SITE_OPEN_GRAPH,
  SITE_TITLE,
  jsonLd,
  siteUrl,
  structuredData,
} from "@/lib/site";

export function generateMetadata(): Metadata {
  return {
    title: { absolute: SITE_TITLE },
    description: SITE_DESCRIPTION,
    alternates: { canonical: "/" },
    openGraph: { ...SITE_OPEN_GRAPH, url: "/" },
    robots: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1 },
  };
}

function Logo({ id }: { id: string }) {
  return (
    <Link href="/" className="flex items-center gap-2.5 font-semibold tracking-tight" aria-label={`${SITE_NAME} home`}>
      {/* Phones show the X icon alone: the full wordmark would push the buttons off the bar. */}
      <span className="sm:hidden">
        <BrandGlyph id={`${id}-icon`} size={32} />
      </span>
      <BrandLogo id={id} className="mos-logo hidden sm:block" />
    </Link>
  );
}

/** Three facts under the hero's buttons, each true of the app today. */
const PROMISES = [
  { icon: "alarm-clock", say: "Set up in about three minutes" },
  { icon: "badge-check", say: "You approve with one click" },
  { icon: "wallet", say: "Never spends past your limit" },
];

/** A tile's words: a small label, one headline and, for a step, one short line. */
function TileHead({
  id,
  eyebrow,
  title,
  sub,
  note,
}: {
  id: string;
  eyebrow: string;
  title: string;
  sub?: string;
  /** Small print the tile must carry to stay honest, such as "coming soon". */
  note?: string;
}) {
  return (
    <header id={id} className="scroll-mt-28">
      <p className="sgm-head sgt-eyebrow">{eyebrow}</p>
      <h3 className="sgm-zoom sgt-title mx-auto">{title}</h3>
      {sub ? <p className="sgt-sub">{sub}</p> : null}
      {note ? <p className="sgt-note mx-auto">{note}</p> : null}
    </header>
  );
}

/** One of the four steps' heading, by its id (step-<id>-title, which the audio tour reads). */
function StepHead({ step }: { step: JourneyStep }) {
  return (
    <div>
      <p className="sgm-head sgt-eyebrow">{step.label}</p>
      <h2 id={`step-${step.id}-title`} className="sgm-zoom sgt-title mx-auto">
        {step.title}
      </h2>
      <p className="sgt-sub">{step.lead}</p>
    </div>
  );
}

/** After signing in from here: the business used last, or the only one, else the list. */
const RETURNING = "/o?open=1";

export default async function Landing({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  // A returning visit goes straight back into the business used last (app/o/opening.ts).
  if (await readSession()) redirect(RETURNING);
  const { error } = await searchParams;
  const { theme } = await preferences();
  const { signInProviders } = config();
  const ownSignIn = config().ownSignIn !== null;
  return (
    <div className="sg">
      {/* Structured data for search engines. React writes script text as it is, and jsonLd
          escapes "<", so the data cannot close the tag. */}
      <script type="application/ld+json">{jsonLd(structuredData(siteUrl()))}</script>
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4">
        Skip to content
      </a>

      <header className="sgt-mc-bar sg-line sg-header sticky top-0 z-20 border-b backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-5">
          <Logo id="sg-logo-top" />
          {/* The five links fit beside the full logo and the buttons from xl (1280 px) up. Below that
              the logo, a menu holding the links (and Sign in on phones), the theme switch, Sign in and
              Get started share one row, none of them wrapping. */}
          <nav aria-label="Main" className="hidden items-center gap-8 whitespace-nowrap text-sm xl:flex">
            <a href="#team" className="sg-link">
              AI team
            </a>
            <a href="#product" className="sg-link">
              How it works
            </a>
            <a href="#result" className="sg-link">
              What you get
            </a>
            <a href="#pricing" className="sg-link">
              Pricing
            </a>
            <a href="#faq" className="sg-link">
              FAQ
            </a>
          </nav>
          <div className="flex shrink-0 items-center gap-1 whitespace-nowrap text-sm">
            <LandingMenu signInHref={`/sign-in?${new URLSearchParams({ returnTo: RETURNING }).toString()}`} />
            <LandingTheme initial={theme} />
            <SignInLink providers={signInProviders} own={ownSignIn} className="sg-link hidden px-3 py-2 sm:inline">Sign in</SignInLink>
            <SignInLink providers={signInProviders} own={ownSignIn} className="sg-btn sg-btn-primary h-9 shrink-0 whitespace-nowrap px-4 text-sm">Get started</SignInLink>
          </div>
        </div>
        <div className="sgm-progress" aria-hidden="true" />
      </header>

      <main id="main">
        {error ? (
          <div className="mx-auto mt-6 max-w-6xl px-5">
            <InlineAlert tone="danger" title="Sign-in did not complete">
              Please try again.
            </InlineAlert>
          </div>
        ) : null}

        {/* Apple-style redo (owner, 2026-12-29: "Too content heavy, almost every section. Too
            boring even ... Inspired by apple.com"): every part of the story is one tile with a
            label, one headline, one line and one picture or example. The examples still play by
            themselves, and show only the moment on screen in one line under them. */}
        {/* Mission control (owner, 2026-12-30: "Primarily Missions Control with some parts taken
            from One Day"): a black stage with Chief MO in the middle and the team circling it. */}
        <section aria-labelledby="hero-title" className="sgt-mc relative isolate px-5 pb-16 pt-20 text-center md:pb-24 md:pt-28">
          <p className="sgm-intro sgt-eyebrow">{SITE_NAME}</p>
          <h1
            id="hero-title"
            className="sgm-intro-title sg-title mx-auto mt-5 max-w-5xl text-5xl font-semibold sm:text-6xl md:text-[5.5rem]"
          >
            Your entire marketing department.
            <br />
            <span className="sgt-mc-gold">On autopilot.</span>
          </h1>
          <p className="sgm-intro sgt-sub" style={{ "--d": "250ms" } as React.CSSProperties}>
            Set the goal and the budget. Your AI team does the rest.
          </p>
          <div
            className="sgm-intro mt-9 flex flex-wrap items-center justify-center gap-3"
            style={{ "--d": "400ms" } as React.CSSProperties}
          >
            <SignInLink providers={signInProviders} own={ownSignIn} className="sg-btn sg-btn-primary h-12 px-7 text-[0.9375rem]">
              Get started <ArrowRight className="size-4" aria-hidden="true" />
            </SignInLink>
            <LandingTour />
          </div>
          <ul
            className="sgm-intro sg-promises mx-auto mt-9"
            style={{ "--d": "480ms" } as React.CSSProperties}
            aria-label="In short"
          >
            {PROMISES.map((p) => (
              <li key={p.say}>
                <Icon3D name={p.icon} size={30} />
                {p.say}
              </li>
            ))}
          </ul>

          <div className="sgm-intro" style={{ "--d": "520ms" } as React.CSSProperties}>
            <TeamOrbit />
          </div>

          <div
            className="sgm-intro sgm-stage mx-auto mt-16 max-w-5xl md:mt-20"
            style={{ "--d": "550ms" } as React.CSSProperties}
          >
            <LandingVideo />
          </div>
        </section>

        <div className="sgt-stack">
          <ProblemSection />

          {/* Phones get a shorter page (owner, 2026-12-31: "the mobile experience feels long,
              boring"): parts marked sgt-wide-only show from 48rem up. */}
          <div className="sgt-wide-only">
            <ProofSection />
          </div>

          <HubSection />

          <TeamBand />

          <DayBand />

          <section id="product" aria-labelledby="product-title" className="sgt-lead">
            <h2 id="product-title" className="sgm-zoom sgt-title">
              Here&apos;s how it works.
            </h2>
            <p className="sgm-head sgt-sub">Four steps. Each example plays by itself. Touch one to try it.</p>
          </section>

{/* The four steps: one after another on wide screens, a row to swipe on phones. */}
          <div className="sgt-stack sgt-swipe sgt-steps">
            <section id="step-setup" data-step="setup" className="sgt sgt-soft">
              <Explainer tile label="Example: setting up a business" beats={EXPLAIN.setup} head={<StepHead step={JOURNEY[0]!} />}>
                <StoryDemo which="setup" />
              </Explainer>
            </section>

            <section id="step-control" data-step="control" aria-labelledby="step-control-title" className="sgt sgt-dark">
              <Explainer tile dark label="Example: the AI controls" beats={EXPLAIN.control} head={<StepHead step={JOURNEY[1]!} />}>
                <ControlDemo />
              </Explainer>
            </section>

            <section id="step-daily" data-step="daily" aria-labelledby="step-daily-title">
              <div className="sgt-lead">
                <StepHead step={JOURNEY[2]!} />
              </div>
              <div className="sgt-stack">
                <div className="sgt-pair">
                  <article className="sg-chapter sgt sgt-art-create sgt-wide-only" data-art="create">
                    <Explainer
                      tile
                      label="Example: a post written in your voice"
                      beats={EXPLAIN.create}
                      head={<TileHead id="feature-create" eyebrow="First" title="It writes in your voice." />}
                    >
                      <FeatureDemo art="create" />
                    </Explainer>
                  </article>
                  <div className="sgt sgt-soft">
                    <Explainer
                      tile
                      label="Example: approving a post from Home"
                      beats={EXPLAIN.daily}
                      head={<TileHead id="step-daily-approve" eyebrow="Then" title="You approve it in one click." />}
                    >
                      <StoryDemo which="daily" />
                    </Explainer>
                  </div>
                </div>
                <article className="sg-chapter sgt sgt-art-publish sgt-wide-only" data-art="publish">
                  <Explainer
                    tile
                    label="Example: one post going out on every channel"
                    beats={EXPLAIN.publish}
                    head={<TileHead id="feature-publish" eyebrow="And on time" title="Out on every channel." />}
                  >
                    <FeatureDemo art="publish" />
                  </Explainer>
                </article>
              </div>
            </section>

            <section id="step-weekly" data-step="weekly" aria-labelledby="step-weekly-title" className="sgt sgt-art-results">
              <article className="sg-chapter w-full" data-art="results">
                <Explainer
                  tile
                  label="Example: your numbers and where they came from"
                  beats={EXPLAIN.results}
                  head={
                    <>
                      <StepHead step={JOURNEY[3]!} />
                      {/* The tour and the tests find the numbers example by this id. */}
                      <span id="feature-results" className="block scroll-mt-28" />
                    </>
                  }
                >
                  <FeatureDemo art="results" />
                </Explainer>
              </article>
            </section>
          </div>

          <section id="result" aria-labelledby="result-title">
            <div className="sgt-lead">
              <h2 id="result-title" className="sgm-zoom sgt-title">
                So, what do you get?
              </h2>
            </div>
            <ul className="sgt-gets sgm-stagger">
              {OUTCOMES.map((o) => (
                <li key={o.title} className="sg-rise">
                  <Icon3D name={o.icon} size={88} className="sg-float" />
                  {o.title}
                </li>
              ))}
            </ul>
            <div className="sgt-stack">
              <article className="sg-chapter sgt sgt-art-plan sgt-wide-only" data-art="plan">
                <Explainer
                  tile
                  label="Example: a month planned for a business and its goal"
                  beats={EXPLAIN.plan}
                  head={<TileHead id="feature-plan" eyebrow="A whole month" title="Planned for your business and your goal." />}
                >
                  <FeatureDemo art="plan" />
                </Explainer>
              </article>
              <div className="sgt-pair sgt-wide-only">
                <article className="sg-chapter sgt sgt-art-ads" data-art="ads">
                  <Explainer
                    tile
                    label="Example: a month of ad spend against a limit"
                    beats={EXPLAIN.ads}
                    head={
                      <TileHead
                        id="feature-ads"
                        eyebrow="Your money"
                        title="Ads that never spend past your limit."
                        note="Coming soon on your own Google and Meta ad accounts. Today it plans the ads and practises on a test account."
                      />
                    }
                  >
                    <FeatureDemo art="ads" />
                  </Explainer>
                </article>
                {/* Owner, 2026-12-20: multi-lingual, multi-currency, regional Indian content,
                    promoted in chosen places. */}
                <article className="sg-chapter sgt sgt-soft" data-art="markets">
                  <Explainer
                    tile
                    label="Example: one post in the language and currency of each market"
                    beats={EXPLAIN.markets}
                    head={<TileHead id="feature-markets" eyebrow="Every language, every place" title="Their language. Their city. Their currency." />}
                  >
                    <div className="sg-stage sg-stage-publish sgd-stage">
                      <MarketsDemo />
                    </div>
                  </Explainer>
                </article>
              </div>
            </div>
          </section>

          <div className="sgt-wide-only">
            <PowersGrid />
          </div>
        </div>

        <PricingSection />

        <section id="faq" aria-labelledby="faq-title" className="px-5 pb-24 md:pb-32">
          <div className="sgt-lead">
            <h2 id="faq-title" className="sgm-head sgt-title">
              Questions, answered
            </h2>
          </div>
          {/* One line per question; open one to read its answer (2026-12-29, Apple-style redo). */}
          <div className="sgt-faq">
            {FAQS.map((f) => (
              <details key={f.question}>
                <summary>{f.question}</summary>
                <p>{f.answer}</p>
              </details>
            ))}
          </div>
        </section>

        <section aria-labelledby="cta-title" className="px-5 pb-24 md:pb-32">
          <div className="sgm-expand sg-cta relative isolate mx-auto max-w-6xl overflow-hidden px-6 py-20 text-center md:py-28">
            <Icon3D name="rocket" size={140} className="sg-float sg-cta-icon-l absolute hidden md:block" />
            <Icon3D name="party-popper" size={120} className="sg-float sg-cta-icon-r absolute hidden md:block" />
            <p className="sg-cta-sub text-lg font-semibold">{SITE_NAME}</p>
            <h2 id="cta-title" className="sg-title sg-title-light mx-auto mt-4 max-w-4xl text-4xl font-semibold md:text-7xl">
              You build your business.
              <br />
              We&apos;ll take care of the marketing.
            </h2>
            <SignInLink providers={signInProviders} own={ownSignIn} className="sg-btn sg-btn-white mt-10 h-14 px-8 text-base">
              Get started <ArrowRight className="size-4" aria-hidden="true" />
            </SignInLink>
          </div>
        </section>
      </main>

      <footer className="sg-line border-t">
        <div className="sg-dim mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-5 py-10 text-sm md:flex-row">
          <Logo id="sg-logo-bottom" />
          <p>
            © {new Date().getFullYear()} {SITE_NAME}
          </p>
        </div>
      </footer>
    </div>
  );
}
