import "./landing.css";

import { InlineAlert } from "@mos/ui";
import { ArrowRight, Plus } from "lucide-react";
import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { redirect } from "next/navigation";

import { ControlArt, FeatureArt, Icon3D } from "@/components/landing-art";
import {
  ChannelStrip,
  FeaturePoints,
  PowersGrid,
  StepsSection,
  TeamBand,
  VersusSection,
} from "@/components/landing-showcase";
import { LandingTour } from "@/components/landing-tour";
import { readSession } from "@/lib/auth";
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
  { name: "rocket", className: "left-[6%] top-[18%]", size: 96, delay: "0s" },
  { name: "trending-up", className: "right-[7%] top-[14%]", size: 104, delay: "1.2s" },
  { name: "megaphone", className: "left-[11%] top-[52%]", size: 84, delay: "0.6s" },
  { name: "sparkles", className: "right-[12%] top-[50%]", size: 76, delay: "1.8s" },
];

export default async function Landing({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  if (await readSession()) redirect("/o");
  const { error } = await searchParams;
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
              Features
            </a>
            <a href="#control" className="sg-link">
              Control
            </a>
            <a href="#faq" className="sg-link">
              FAQ
            </a>
          </nav>
          <div className="flex items-center gap-1 text-sm">
            <a href={SIGN_IN} className="sg-link hidden px-3 py-2 sm:inline">
              Sign in
            </a>
            <a href={SIGN_IN} className="sg-btn sg-btn-primary h-9 px-4 text-sm">
              Start growing
            </a>
          </div>
        </div>
      </header>

      <main id="main">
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
            <Icon3D
              key={i.name}
              name={i.name}
              size={i.size}
              className={`sg-float pointer-events-none absolute hidden lg:block ${i.className}`}
            />
          ))}
          <p className="sg-pill sg-muted mx-auto inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-xs font-medium">
            <span className="sg-dot size-1.5 rounded-full" aria-hidden="true" />
            Your AI marketing team
          </p>
          <h1
            id="hero-title"
            className="sg-title mx-auto mt-7 max-w-6xl text-5xl font-semibold sm:text-6xl md:text-[5.5rem]"
          >
            Marketing that
            <br />
            <span className="sg-gradient">runs itself.</span>
          </h1>
          <p className="sg-muted mx-auto mt-7 max-w-xl text-lg leading-relaxed md:text-xl">
            Set a goal. Set a budget. {SITE_NAME} does the rest, day and night.
          </p>
          <div className="mt-10 flex flex-wrap items-center justify-center gap-3">
            <a href={SIGN_IN} className="sg-btn sg-btn-primary h-12 px-7 text-[15px]">
              Start growing <ArrowRight className="size-4" aria-hidden="true" />
            </a>
            <a href="#product" className="sg-btn sg-btn-ghost h-12 px-7 text-[15px]">
              See what it does
            </a>
            <LandingTour />
          </div>

          <div className="mx-auto mt-20 max-w-5xl md:mt-24">
            <div className="sg-shot">
              <Image
                src="/landing/setup-goals.webp"
                alt="Super Grow OS guided setup: choosing marketing goals such as more sales, more enquiries and showing up in Google search"
                width={2000}
                height={1406}
                unoptimized
                loading="eager"
                fetchPriority="high"
                sizes="(min-width: 1024px) 1024px, 100vw"
                className="h-auto w-full"
              />
            </div>
          </div>
        </section>

        <ChannelStrip />

        <section aria-labelledby="pain-title" className="mx-auto max-w-6xl px-5 pt-28 text-center md:pt-36">
          <h2 id="pain-title" className="sg-title text-4xl font-semibold md:text-5xl">
            Marketing is a full-time job.
          </h2>
          <ul className="mt-12 grid grid-cols-2 gap-4 md:grid-cols-4">
            {PAINS.map((p, i) => (
              <li key={p.pain} className="sg-pain">
                <Icon3D name={p.icon} size={88} className="sg-float mx-auto" />
                <span className="sg-pain-text" style={{ animationDelay: `${i * 0.4}s` }}>
                  {p.pain}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-10 text-xl font-semibold md:text-2xl">
            <span className="sg-gradient">Hand all of it over.</span>
          </p>
        </section>

        <TeamBand />

        <section id="product" aria-labelledby="product-title" className="mx-auto max-w-6xl px-5 py-24 md:py-32">
          <div className="mx-auto max-w-4xl text-center">
            <p className="sg-eyebrow">What it does</p>
            <h2 id="product-title" className="sg-title mt-4 text-4xl font-semibold sm:text-5xl md:text-7xl">
              Five jobs. <span className="sg-gradient">Done for you.</span>
            </h2>
            <p className="sg-muted mx-auto mt-6 max-w-xl text-lg leading-relaxed md:text-xl">
              From the first idea to the final number, without you lifting a finger.
            </p>
          </div>
          <div className="mt-20 flex flex-col gap-24 md:mt-28 md:gap-36">
            {FEATURES.map((f, i) => (
              <article
                key={f.title}
                id={`feature-${f.art}`}
                className={`flex flex-col items-center gap-10 md:gap-16 ${i % 2 ? "md:flex-row-reverse" : "md:flex-row"}`}
              >
                <div className="md:w-[44%]">
                  <p className="flex items-center gap-3">
                    <span className="sg-num" aria-hidden="true">
                      {String(i + 1).padStart(2, "0")}
                    </span>
                    <span className="sg-eyebrow">{f.eyebrow}</span>
                  </p>
                  <h3 className="sg-title mt-4 text-4xl font-semibold sm:text-5xl lg:text-6xl">{f.title}</h3>
                  <p className="sg-muted mt-5 text-lg leading-relaxed md:text-xl">{f.body}</p>
                  <FeaturePoints art={f.art} />
                </div>
                <div className="w-full md:w-[56%]">
                  <FeatureArt art={f.art} icon={f.icon} />
                </div>
              </article>
            ))}
          </div>
        </section>

        <PowersGrid />

        <VersusSection />

        <section id="control" aria-labelledby="control-title" className="sg-band px-5 py-24 md:py-32">
          <div className="mx-auto flex max-w-6xl flex-col items-center gap-12 md:flex-row md:gap-16">
            <div className="md:w-[44%]">
              <p className="sg-eyebrow sg-eyebrow-light">Control</p>
              <h2 id="control-title" className="sg-title sg-title-light mt-3 text-4xl font-semibold md:text-5xl">
                It runs.
                <br />
                You rule.
              </h2>
              <ul className="mt-8 flex flex-col gap-4">
                {GUARDRAILS.map((g) => (
                  <li key={g.title} className="sg-guard">
                    <Icon3D name={g.icon} size={44} />
                    <span>{g.title}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="w-full md:w-[56%]">
              <ControlArt />
            </div>
          </div>
        </section>

        <StepsSection signIn={SIGN_IN} />

        <section id="faq" aria-labelledby="faq-title" className="px-5 py-24 md:py-32">
          <div className="mx-auto grid max-w-6xl gap-12 md:grid-cols-[1fr_1.6fr]">
            <h2 id="faq-title" className="sg-title text-4xl font-semibold md:text-5xl">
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
          <div className="sg-cta relative isolate mx-auto max-w-6xl overflow-hidden px-6 py-20 text-center md:py-28">
            <Icon3D name="rocket" size={140} className="sg-float sg-cta-icon-l absolute hidden md:block" />
            <Icon3D name="party-popper" size={120} className="sg-float sg-cta-icon-r absolute hidden md:block" />
            <h2 id="cta-title" className="sg-title sg-title-light mx-auto max-w-4xl text-4xl font-semibold md:text-7xl">
              Put your marketing on autopilot.
            </h2>
            <p className="sg-cta-sub mx-auto mt-5 max-w-md text-lg">A few short steps. Then it runs.</p>
            <a href={SIGN_IN} className="sg-btn sg-btn-white mt-10 h-14 px-8 text-base">
              Start growing <ArrowRight className="size-4" aria-hidden="true" />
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
