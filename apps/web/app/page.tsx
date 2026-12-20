import "./landing.css";
import "@mos/ui/css/landing-story.css";
import "@mos/ui/css/landing-motion.css";

import { InlineAlert } from "@mos/ui";
import { ArrowRight, Plus } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { Icon3D } from "@/components/landing-art";
import { ControlDemo, FeatureDemo } from "@/components/landing-demos";
import { PricingSection } from "@/components/landing-pricing";
import {
  Chapter,
  ChapterNav,
  PowersGrid,
  StepsSection,
  TeamBand,
  VersusSection,
} from "@/components/landing-showcase";
import { EverywhereSection, HubSection, ProofSection } from "@/components/landing-story";
import { LandingTheme } from "@/components/landing-theme";
import { LandingTour } from "@/components/landing-tour";
import { LandingVideo } from "@/components/landing-video";
import { readSession } from "@/lib/auth";
import { preferences } from "@/lib/preferences-server";
import {
  FAQS,
  FEATURES,
  GUARDRAILS,
  PAINS,
  SITE_DESCRIPTION,
  SITE_NAME,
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
    robots: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1 },
  };
}

const SIGN_IN = "/auth/login";

function Logo({ id }: { id: string }) {
  return (
    <Link href="/" className="flex items-center gap-2.5 font-semibold tracking-tight" aria-label={`${SITE_NAME} home`}>
      <svg viewBox="0 0 32 32" className="size-7" aria-hidden="true">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#4285f4" />
            <stop offset="0.5" stopColor="#9b72cb" />
            <stop offset="1" stopColor="#d96570" />
          </linearGradient>
        </defs>
        <rect width="32" height="32" rx="9" fill={`url(#${id})`} />
        <path
          d="M7 22 L13 16 L17 19 L25 11 M19 11 H25 V17"
          stroke="#ffffff"
          strokeWidth="2.4"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      <span className="whitespace-nowrap">{SITE_NAME}</span>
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

export default async function Landing({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  if (await readSession()) redirect("/o");
  const { error } = await searchParams;
  const { theme } = await preferences();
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
          <nav aria-label="Main" className="hidden items-center gap-8 text-sm md:flex">
            <a href="#team" className="sg-link">
              AI team
            </a>
            <a href="#product" className="sg-link">
              How it works
            </a>
            <a href="#control" className="sg-link">
              Control
            </a>
            <a href="#pricing" className="sg-link">
              Pricing
            </a>
            <a href="#faq" className="sg-link">
              FAQ
            </a>
          </nav>
          <div className="flex items-center gap-1 text-sm">
            <LandingTheme initial={theme} />
            <a href={SIGN_IN} className="sg-link hidden px-3 py-2 sm:inline">
              Sign in
            </a>
            <a href={SIGN_IN} className="sg-btn sg-btn-primary h-9 px-4 text-sm">
              Get started
            </a>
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
            <a href={SIGN_IN} className="sg-btn sg-btn-primary h-12 px-7 text-[15px]">
              Switch on your AI marketing team <ArrowRight className="size-4" aria-hidden="true" />
            </a>
            <LandingTour />
          </div>

          <div
            className="sgm-intro sgm-stage mx-auto mt-20 max-w-5xl md:mt-24"
            style={{ "--d": "550ms" } as React.CSSProperties}
          >
            <LandingVideo />
          </div>
        </section>

        {/* The pitch: the problem in detail first, then the matching fix. */}
        <EverywhereSection />

        <ProofSection />

        {/* Pinned while it plays out, where motion is on: see .sgm-pin in landing-motion.css. */}
        <section aria-labelledby="pain-title" className="sgm-pin mx-auto max-w-6xl px-5 pt-28 text-center md:pt-36">
          <div className="sgm-pin-stage">
            <h2 id="pain-title" className="sgm-pin-title sg-title text-4xl font-semibold md:text-6xl">
              Marketing is a full-time job.
            </h2>
            <ul className="mt-12 grid grid-cols-2 gap-4 md:grid-cols-5">
              {PAINS.map((p, i) => (
                <li
                  key={p.pain}
                  className={`sgm-pin-item sg-pain ${i === PAINS.length - 1 && PAINS.length % 2 ? "col-span-2 md:col-span-1" : ""}`}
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
              <span className="sg-gradient">And it never stops.</span>
            </p>
          </div>
        </section>

        <HubSection />

        <TeamBand />

        <section id="product" aria-labelledby="product-title" className="sg-sky px-5 py-24 md:py-32">
          <div className="mx-auto max-w-6xl">
          <div className="mx-auto max-w-4xl text-center">
            <h2 id="product-title" className="sgm-zoom sg-title text-4xl font-semibold sm:text-5xl md:text-7xl">
              Here&apos;s <span className="sg-gradient">how it works.</span>
            </h2>
            <p className="sgm-head sg-muted mx-auto mt-6 max-w-xl text-lg leading-relaxed md:text-xl">
              Five jobs. One connected system.
            </p>
          </div>
          <div className="sgm-chapters mt-24 md:mt-32">
            <ChapterNav />
            <div className="flex flex-col gap-28 pt-16 md:gap-40">
              {FEATURES.map((f, i) => (
                <Chapter key={f.title} index={i} feature={f}>
                  <FeatureDemo art={f.art} />
                </Chapter>
              ))}
            </div>
          </div>
          </div>
        </section>

        <PowersGrid />

        <VersusSection />

        <section id="control" aria-labelledby="control-title" className="sg-band px-5 py-24 md:py-32">
          <div className="mx-auto flex max-w-6xl flex-col items-center gap-12 md:flex-row md:gap-16">
            <div className="md:w-[44%]">
              <h2 id="control-title" className="sgm-head sg-title sg-title-light text-4xl font-semibold md:text-5xl">
                It runs.
                <br />
                You rule.
              </h2>
              <p className="sg-title sg-title-light mt-6 text-2xl font-semibold">You&apos;re always the boss.</p>
              <p className="sg-cta-sub mt-3 text-lg leading-relaxed">
                Choose what AI can do independently, what needs your approval and what should never happen without
                you.
              </p>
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

        <StepsSection />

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
                  <p className="sg-muted mt-3 max-w-2xl text-[15px] leading-relaxed">{f.answer}</p>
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
            <a href={SIGN_IN} className="sg-btn sg-btn-white mt-10 h-14 px-8 text-base">
              Get started <ArrowRight className="size-4" aria-hidden="true" />
            </a>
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
