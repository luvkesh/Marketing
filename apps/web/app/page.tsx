import "./landing.css";
import "@mos/ui/css/landing-story.css";
import "@mos/ui/css/landing-motion.css";
import "@mos/ui/css/landing-explainer.css";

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
import {
  ChapterNav,
  ExplainerHead,
  PowersGrid,
  StoryStep,
  StoryStepHead,
  TeamBand,
  VersusSection,
} from "@/components/landing-showcase";
import { HubSection, ProblemSection, ProofSection } from "@/components/landing-story";
import { EXPLAIN } from "@/lib/site-explainers";
import { OUTCOMES } from "@/lib/site-showcase";
import { JOURNEY } from "@/lib/site-story";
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
  GUARDRAILS,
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

/** 3D icons floating around the hero headline, on wide screens only. */
const HERO_ICONS = [
  { name: "rocket", className: "left-[6%] top-[18%]", size: 96, depth: 1.6 },
  { name: "trending-up", className: "right-[7%] top-[14%]", size: 104, depth: 2.2 },
  { name: "megaphone", className: "left-[11%] top-[52%]", size: 84, depth: 0.9 },
  { name: "sparkles", className: "right-[12%] top-[50%]", size: 76, depth: 1.3 },
];

/** Three facts under the hero's buttons, each true of the app today. */
const PROMISES = [
  { icon: "alarm-clock", say: "Set up in about three minutes" },
  { icon: "badge-check", say: "You approve with one click" },
  { icon: "wallet", say: "Never spends past your limit" },
];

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

      <header className="sg-line sg-header sticky top-0 z-20 border-b backdrop-blur-xl">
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

      <main id="main" className="sg-sky sg-sky-page">
        {error ? (
          <div className="mx-auto mt-6 max-w-6xl px-5">
            <InlineAlert tone="danger" title="Sign-in did not complete">
              Please try again.
            </InlineAlert>
          </div>
        ) : null}

        <section aria-labelledby="hero-title" className="relative isolate px-5 pt-20 text-center md:pt-28">
          <div className="sg-glow -z-10" aria-hidden="true" />
          {HERO_ICONS.map((i) => (
            <span
              key={i.name}
              className={`sgm-par pointer-events-none absolute hidden lg:block ${i.className}`}
              style={{ "--depth": i.depth } as React.CSSProperties}
            >
              <Icon3D name={i.name} size={i.size} className="sg-float" />
            </span>
          ))}
          <p className="sgm-intro sg-pill sg-muted mx-auto inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-xs font-medium">
            <span className="sg-dot size-1.5 rounded-full" aria-hidden="true" />
            {SITE_NAME}
          </p>
          <h1
            id="hero-title"
            className="sgm-intro-title sg-title mx-auto mt-7 max-w-5xl text-5xl font-semibold sm:text-6xl md:text-[5rem]"
          >
            Your entire marketing department.
            <br />
            <span className="sg-gradient">On autopilot.</span>
          </h1>
          <p
            className="sgm-intro sg-muted mx-auto mt-7 max-w-xl text-lg leading-relaxed md:text-xl"
            style={{ "--d": "250ms" } as React.CSSProperties}
          >
            Tell it your goal and your budget. Your AI team plans the month, writes every post, puts it out, runs
            your ads and tells you what worked, inside the rules you set.
          </p>
          <div
            className="sgm-intro mt-10 flex flex-wrap items-center justify-center gap-3"
            style={{ "--d": "400ms" } as React.CSSProperties}
          >
            <SignInLink providers={signInProviders} own={ownSignIn} className="sg-btn sg-btn-primary h-auto min-h-12 px-5 py-2 text-[0.9375rem] sm:h-12 sm:px-7">
              Switch on your AI marketing team <ArrowRight className="size-4" aria-hidden="true" />
            </SignInLink>
            <LandingTour />
          </div>
          <ul
            className="sgm-intro sg-promises mx-auto mt-10"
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

          <div
            className="sgm-intro sgm-stage mx-auto mt-20 max-w-5xl md:mt-24"
            style={{ "--d": "550ms" } as React.CSSProperties}
          >
            <LandingVideo />
          </div>
        </section>

        {/* The story (2026-12-27 redo): the problem as one Monday, the research, the calmer way,
            the team, four steps, then what you get. Every example plays by itself beside the
            words that say what it shows (components/landing-explainer.tsx); touching one hands
            it to the visitor. */}
        <ProblemSection />

        <ProofSection />

        <HubSection />

        <TeamBand />

        <section id="product" aria-labelledby="product-title" className="sg-sky px-5 pb-8 pt-24 md:pt-32">
          <div className="mx-auto max-w-4xl text-center">
            <h2 id="product-title" className="sgm-zoom sg-title text-4xl font-semibold sm:text-5xl md:text-7xl">
              Here&apos;s <span className="sg-gradient">how it works.</span>
            </h2>
            <p className="sgm-head sg-muted mx-auto mt-6 max-w-xl text-lg leading-relaxed md:text-xl">
              Four steps. Each example below plays by itself, so you can just watch. Or touch one and try it.
            </p>
          </div>
        </section>

        {/* One wrapper for the four steps, so the step bar stays on screen through all of them. */}
        <div className="sgm-chapters">
          <ChapterNav />

          <section className="sg-sky px-5 pt-4">
            <div className="mx-auto max-w-6xl">
              <StoryStep step={JOURNEY[0]!} head={false}>
                <Explainer
                  label="Example: setting up a business"
                  beats={EXPLAIN.setup}
                  head={<StoryStepHead step={JOURNEY[0]!} left />}
                >
                  <StoryDemo which="setup" />
                </Explainer>
              </StoryStep>
            </div>
          </section>

          <section id="step-control" data-step="control" aria-labelledby="step-control-title" className="sg-band mt-24 px-5 py-20 md:mt-32 md:py-28">
            <div className="mx-auto max-w-6xl">
              <Explainer
                dark
                flip
                label="Example: the AI controls"
                beats={EXPLAIN.control}
                head={<StoryStepHead step={JOURNEY[1]!} light />}
              >
                <ControlDemo />
              </Explainer>
              <ul className="mt-12 flex flex-wrap justify-center gap-3">
                {GUARDRAILS.map((g) => (
                  <li key={g.title} className="sg-guard">
                    <Icon3D name={g.icon} size={36} />
                    <span>{g.title}</span>
                  </li>
                ))}
              </ul>
            </div>
          </section>

          <section className="sg-sky px-5 py-24 md:py-32">
            <div className="mx-auto max-w-6xl">
              <StoryStep step={JOURNEY[2]!}>
                <div className="mt-16 flex flex-col gap-24 md:gap-32">
                  <article className="sg-chapter" data-art="create">
                    <Explainer
                      label="Example: a post written in your voice"
                      beats={EXPLAIN.create}
                      head={<ExplainerHead id="feature-create" eyebrow="First" title="It writes in your voice, and checks every word." />}
                    >
                      <FeatureDemo art="create" />
                    </Explainer>
                  </article>
                  <Explainer
                    flip
                    label="Example: approving a post from Home"
                    beats={EXPLAIN.daily}
                    head={<ExplainerHead id="step-daily-approve" eyebrow="Then" title="You approve it with one click." />}
                  >
                    <StoryDemo which="daily" />
                  </Explainer>
                  <article className="sg-chapter" data-art="publish">
                    <Explainer
                      label="Example: one post going out on every channel"
                      beats={EXPLAIN.publish}
                      head={<ExplainerHead id="feature-publish" eyebrow="And on time" title="It goes out on every channel." />}
                    >
                      <FeatureDemo art="publish" />
                    </Explainer>
                  </article>
                </div>
              </StoryStep>

              <StoryStep step={JOURNEY[3]!} head={false} className="mt-32 md:mt-48">
                <article className="sg-chapter" data-art="results">
                  <Explainer
                    flip
                    label="Example: your numbers and where they came from"
                    beats={EXPLAIN.results}
                    head={
                      <>
                        <StoryStepHead step={JOURNEY[3]!} left />
                        {/* The tour and the tests find the numbers example by this id. */}
                        <span id="feature-results" className="block scroll-mt-28" />
                      </>
                    }
                  >
                    <FeatureDemo art="results" />
                  </Explainer>
                </article>
              </StoryStep>
            </div>
          </section>
        </div>

        <section id="result" aria-labelledby="result-title" className="px-5 py-24 md:py-32">
          <div className="mx-auto max-w-6xl">
            <div className="mx-auto max-w-3xl text-center">
              <h2 id="result-title" className="sgm-zoom sg-title text-4xl font-semibold sm:text-5xl md:text-7xl">
                So, <span className="sg-gradient">what do you get?</span>
              </h2>
            </div>
            <ul className="sg-outcomes sgm-stagger mt-14">
              {OUTCOMES.map((o) => (
                <li key={o.title} className="sg-outcome sg-rise">
                  <Icon3D name={o.icon} size={96} className="sg-float" />
                  {o.title}
                  <span className="sg-outcome-sub">{o.sub}</span>
                </li>
              ))}
            </ul>
            <div className="mt-24 flex flex-col gap-24 md:gap-32">
              <article className="sg-chapter" data-art="plan">
                <Explainer
                  label="Example: a month planned for a business and its goal"
                  beats={EXPLAIN.plan}
                  head={<ExplainerHead id="feature-plan" eyebrow="A whole month" title="Planned for your business and your goal." />}
                >
                  <FeatureDemo art="plan" />
                </Explainer>
              </article>
              <article className="sg-chapter" data-art="ads">
                <Explainer
                  flip
                  label="Example: a month of ad spend against a limit"
                  beats={EXPLAIN.ads}
                  head={<ExplainerHead id="feature-ads" eyebrow="Your money" title="Ads that never spend past your limit." />}
                >
                  <FeatureDemo art="ads" />
                </Explainer>
              </article>
              {/* Owner, 2026-12-20: multi-lingual, multi-currency, regional Indian content,
                  promoted in chosen places. */}
              <article className="sg-chapter" data-art="markets">
                <Explainer
                  label="Example: one post in the language and currency of each market"
                  beats={EXPLAIN.markets}
                  head={
                    <ExplainerHead
                      id="feature-markets"
                      eyebrow="Every language, every place"
                      title="Their language. Their city. Their currency."
                      lead="Pair a place, from a whole state to one city, with its languages and its currency. A person approves every version before it goes out."
                    />
                  }
                >
                  <div className="sg-stage sg-stage-publish sgd-stage">
                    <MarketsDemo />
                  </div>
                </Explainer>
              </article>
            </div>
          </div>
        </section>

        <PowersGrid />

        <VersusSection />

        <PricingSection />

        <section id="faq" aria-labelledby="faq-title" className="px-5 py-24 md:py-32">
          <div className="mx-auto max-w-6xl">
            <h2 id="faq-title" className="sgm-head sg-title text-center text-4xl font-semibold md:text-5xl">
              Questions, answered
            </h2>
            {/* Every answer is open: nothing to press to read it (2026-12-27 redo). */}
            <dl className="sg-faq mt-12">
              {FAQS.map((f) => (
                <div key={f.question} className="sg-faq-item">
                  <dt className="text-lg font-semibold">{f.question}</dt>
                  <dd className="sg-muted mt-2 text-[0.9375rem] leading-relaxed">{f.answer}</dd>
                </div>
              ))}
            </dl>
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
