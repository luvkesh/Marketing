import "./landing.css";
import "@mos/ui/css/landing-story.css";
import "@mos/ui/css/landing-motion.css";

import { InlineAlert } from "@mos/ui";
import { ArrowRight, Plus } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { BrandGlyph, BrandLogo } from "@/components/brand-mark";
import { Icon3D } from "@/components/landing-art";
import { ControlDemo, FeatureDemo, MarketsDemo, StoryDemo } from "@/components/landing-demos";
import { PricingSection } from "@/components/landing-pricing";
import {
  Chapter,
  ChapterNav,
  PowersGrid,
  StoryStep,
  StoryStepHead,
  TeamBand,
  VersusSection,
} from "@/components/landing-showcase";
import { EverywhereSection, HubSection, ProofSection } from "@/components/landing-story";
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
  PAINS,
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
            You set the goals. You set the budgets. Your AI marketing team takes care of everything else.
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

          <div
            className="sgm-intro sgm-stage mx-auto mt-20 max-w-5xl md:mt-24"
            style={{ "--d": "550ms" } as React.CSSProperties}
          >
            <LandingVideo />
          </div>
        </section>

        {/* The story follows the landing film: the problem, the calmer way, the team, the four
            steps, and what you get. Pinned while it plays out, where motion is on (.sgm-pin). */}
        <section id="problem" aria-labelledby="pain-title" className="sgm-pin mx-auto max-w-6xl px-5 pt-28 text-center md:pt-36">
          <div className="sgm-pin-stage">
            <p className="sg-eyebrow">The problem</p>
            <h2 id="pain-title" className="sgm-pin-title sg-title mt-4 text-4xl font-semibold md:text-6xl">
              Marketing never stops.
            </h2>
            <ul className="mt-12 grid grid-cols-2 gap-4 md:grid-cols-4">
              {PAINS.map((p, i) => (
                <li
                  key={p.pain}
                  className="sgm-pin-item sg-pain"
                  style={{ "--i": i } as React.CSSProperties}
                >
                  <Icon3D name={p.icon} size={88} className="sg-float mx-auto" />
                  {/* The inner span stays inline, so the strike-through follows each line of the text. */}
                  <span>
                    <span className="sg-pain-text" style={{ animationDelay: `${i * 0.4}s` }}>
                      {p.pain}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
            <p className="sgm-pin-end mt-10 text-2xl font-semibold md:text-4xl">
              <span className="sg-gradient">So much to do. Every single day.</span>
            </p>
          </div>
        </section>

        <EverywhereSection />

        <ProofSection />

        <HubSection />

        <TeamBand />

        <PowersGrid />

        <section id="product" aria-labelledby="product-title" className="sg-sky px-5 pb-16 pt-24 md:pt-32">
          <div className="mx-auto max-w-4xl text-center">
            <h2 id="product-title" className="sgm-zoom sg-title text-4xl font-semibold sm:text-5xl md:text-7xl">
              Here&apos;s <span className="sg-gradient">how it works.</span>
            </h2>
            <p className="sgm-head sg-muted mx-auto mt-6 max-w-xl text-lg leading-relaxed md:text-xl">
              Four simple steps. Try each one right here.
            </p>
          </div>
        </section>

        {/* One wrapper for the four steps, so the step bar stays on screen through all of them. */}
        <div className="sgm-chapters">
          <ChapterNav />

        <section className="sg-sky px-5 pt-8">
          <div className="mx-auto max-w-6xl">
            <StoryStep step={JOURNEY[0]!}>
              <div className="sgm-tilt mx-auto mt-12 max-w-5xl">
                <StoryDemo which="setup" />
              </div>
            </StoryStep>
          </div>
        </section>

        <section id="step-control" data-step="control" aria-labelledby="step-control-title" className="sg-band mt-24 px-5 py-24 md:mt-32 md:py-32">
          <div className="mx-auto flex max-w-6xl flex-col items-center gap-12 md:flex-row md:gap-16">
            <div className="md:w-[44%]">
              <StoryStepHead step={JOURNEY[1]!} light />
              <ul className="mt-8 flex flex-col gap-4">
                {GUARDRAILS.map((g) => (
                  <li key={g.title} className="sg-guard">
                    <Icon3D name={g.icon} size={44} />
                    <span>{g.title}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="sgm-tilt w-full md:w-[56%]">
              <ControlDemo />
            </div>
          </div>
        </section>

        <section className="sg-sky px-5 py-24 md:py-32">
          <div className="mx-auto max-w-6xl">
            <StoryStep step={JOURNEY[2]!}>
              <div className="mt-16 flex flex-col gap-24 md:gap-32">
                <Chapter art="create" eyebrow="First" title="Your AI team writes it, and checks every word.">
                  <FeatureDemo art="create" />
                </Chapter>
                <article>
                  <header id="step-daily-approve" className="mx-auto max-w-4xl scroll-mt-24 text-center">
                    <p className="sgm-head sg-eyebrow">Then</p>
                    <h3 className="sgm-zoom sg-title mx-auto mt-4 max-w-3xl text-3xl font-semibold md:text-5xl">
                      You approve it with one click. Another day? Just drag it.
                    </h3>
                  </header>
                  <div className="sgm-tilt mx-auto mt-12 max-w-5xl">
                    <StoryDemo which="daily" />
                  </div>
                </article>
                <Chapter art="publish" eyebrow="And" title="It goes out on time, on every channel.">
                  <FeatureDemo art="publish" />
                </Chapter>
              </div>
            </StoryStep>

            <StoryStep step={JOURNEY[3]!} className="mt-32 md:mt-48">
              <div className="mt-16">
                <Chapter art="results" eyebrow="Tap a number" title="Every figure shows where it came from.">
                  <FeatureDemo art="results" />
                </Chapter>
              </div>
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
              <Chapter art="plan" eyebrow="A whole month" title="Planned for your business and your goal.">
                <FeatureDemo art="plan" />
              </Chapter>
              <Chapter art="ads" eyebrow="Your money" title="Ads that never spend past your limit.">
                <FeatureDemo art="ads" />
              </Chapter>
              {/* Owner, 2026-12-20: multi-lingual, multi-currency, regional Indian content,
                  promoted in chosen places. Same look as a feature chapter, on the blue stage. */}
              <article className="sg-chapter" data-art="markets">
                <header id="feature-markets" className="mx-auto max-w-4xl scroll-mt-24 text-center">
                  <p className="sgm-head sg-eyebrow">Every language, every place</p>
                  <h3 className="sgm-zoom sg-title mx-auto mt-4 max-w-3xl text-3xl font-semibold md:text-5xl">
                    Their language. Their city. Their currency.
                  </h3>
                  <p className="sgm-head sg-muted mx-auto mt-5 max-w-2xl text-lg leading-relaxed">
                    Set up markets that pair a place, from a whole state to one city, with its languages and its currency.
                    Each version of a post is checked, so a rupee price can never slip into a dirham market, and a
                    person approves it before it goes out.
                  </p>
                </header>
                <div className="sgm-tilt mx-auto mt-12 max-w-5xl md:mt-14">
                  <div className="sg-stage sg-stage-publish sgd-stage">
                    <MarketsDemo />
                  </div>
                </div>
              </article>
            </div>
          </div>
        </section>

        <VersusSection />

        <PricingSection />

        <section id="faq" aria-labelledby="faq-title" className="px-5 py-24 md:py-32">
          <div className="mx-auto grid max-w-6xl gap-12 md:grid-cols-[1fr_1.6fr]">
            <h2 id="faq-title" className="sgm-head sg-title text-4xl font-semibold md:text-5xl">
              Questions
            </h2>
            <div>
              {FAQS.map((f) => (
                <details key={f.question} className="sg-line border-b py-6 first:pt-0">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-6">
                    <h3 className="text-lg font-medium">{f.question}</h3>
                    <Plus className="sg-plus sg-muted size-5 shrink-0" aria-hidden="true" />
                  </summary>
                  <p className="sg-muted mt-3 max-w-2xl text-[0.9375rem] leading-relaxed">{f.answer}</p>
                </details>
              ))}
            </div>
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
