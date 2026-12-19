import "./landing.css";

import { InlineAlert } from "@mos/ui";
import {
  ArrowRight,
  CalendarRange,
  Check,
  ChartLine,
  KeyRound,
  Megaphone,
  PenLine,
  Plus,
  Power,
  Send,
  ShieldCheck,
  type LucideIcon,
} from "lucide-react";
import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { redirect } from "next/navigation";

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
const FEATURE_ICONS: LucideIcon[] = [CalendarRange, PenLine, Send, Megaphone, ChartLine];
const GUARDRAIL_ICONS: LucideIcon[] = [ShieldCheck, Power, KeyRound];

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

function FeatureCard({ title, body, Icon }: { title: string; body: string; Icon: LucideIcon }) {
  return (
    <>
      <span className="sg-icon">
        <Icon className="size-5" aria-hidden="true" />
      </span>
      <h3 className="mt-6 text-lg font-semibold">{title}</h3>
      <p className="sg-muted mt-2 text-[15px] leading-relaxed">{body}</p>
    </>
  );
}

export default async function Landing({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  if (await readSession()) redirect("/o");
  const { error } = await searchParams;
  const features = FEATURES.map((f, i) => ({ ...f, Icon: FEATURE_ICONS[i] ?? ChartLine }));
  const results = features[features.length - 1];
  const tiles = features.slice(0, -1);
  return (
    <div className="sg">
      <script
        type="application/ld+json"
        // Structured data for search engines; jsonLd escapes "<" so it cannot close the tag.
        dangerouslySetInnerHTML={{ __html: jsonLd(structuredData(siteUrl())) }}
      />
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4">
        Skip to content
      </a>

      <header className="sg-line sg-header sticky top-0 z-20 border-b backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-5">
          <Logo id="sg-logo-top" />
          <nav aria-label="Main" className="hidden items-center gap-8 text-sm md:flex">
            <a href="#product" className="sg-link">
              Product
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
              Get started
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

        <section aria-labelledby="hero-title" className="relative isolate px-5 pt-20 text-center md:pt-32">
          <div className="sg-glow -z-10" aria-hidden="true" />
          <p className="sg-pill sg-muted mx-auto inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-xs font-medium">
            <span className="sg-dot size-1.5 rounded-full" aria-hidden="true" />
            For founders, business owners and CMOs
          </p>
          <h1
            id="hero-title"
            className="sg-title mx-auto mt-7 max-w-6xl text-5xl font-semibold sm:text-6xl md:text-[5.5rem]"
          >
            Grow faster.
            <br />
            <span className="sg-gradient">Without a bigger team.</span>
          </h1>
          <p className="sg-muted mx-auto mt-7 max-w-xl text-lg leading-relaxed md:text-xl">
            {SITE_NAME} is the AI marketing team that plans, writes, publishes, runs ads and reports every day, inside
            the budget and rules you set. You stay the boss.
          </p>
          <div className="mt-10 flex flex-wrap items-center justify-center gap-3">
            <a href={SIGN_IN} className="sg-btn sg-btn-primary h-12 px-7 text-[15px]">
              Get started <ArrowRight className="size-4" aria-hidden="true" />
            </a>
            <a href="#product" className="sg-btn sg-btn-ghost h-12 px-7 text-[15px]">
              See what it does
            </a>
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

        <section aria-labelledby="pain-title" className="mx-auto max-w-6xl px-5 pt-24 md:pt-32">
          <h2 id="pain-title" className="sg-title mx-auto max-w-3xl text-center text-4xl font-semibold md:text-6xl">
            Sound familiar?
          </h2>
          <p className="sg-muted mx-auto mt-5 max-w-2xl text-center text-lg leading-relaxed">
            Most businesses don&apos;t fail at marketing for lack of ideas. They run out of time, money and trust.
          </p>
          <ul className="mt-16 grid gap-4 md:grid-cols-2">
            {PAINS.map((p) => (
              <li key={p.pain} className="sg-card p-8">
                <h3 className="text-xl font-semibold tracking-tight">{p.pain}</h3>
                <p className="mt-4 flex gap-3 text-[15px] leading-relaxed">
                  <Check className="sg-accent mt-0.5 size-5 shrink-0" aria-hidden="true" />
                  <span className="sg-muted">{p.fix}</span>
                </p>
              </li>
            ))}
          </ul>
        </section>

        <section id="product" aria-labelledby="product-title" className="mx-auto max-w-6xl px-5 py-24 md:py-32">
          <h2 id="product-title" className="sg-title mx-auto max-w-5xl text-center text-4xl font-semibold md:text-6xl">
            Everything a marketing team does.
            <br />
            <span className="sg-gradient">Done every day.</span>
          </h2>
          <ul className="mt-16 grid gap-4 md:grid-cols-6">
            {tiles.map((f) => (
              <li key={f.title} className="sg-card p-8 md:col-span-2">
                <FeatureCard {...f} />
              </li>
            ))}
            {results ? (
              <li className="sg-card flex flex-col gap-6 p-8 md:col-span-4 md:flex-row md:items-center">
                <div className="md:w-2/5">
                  <FeatureCard {...results} />
                </div>
                <div className="sg-frame overflow-hidden rounded-xl md:w-3/5">
                  <Image
                    src="/landing/kpi-trend.webp"
                    alt="Weekly website sessions chart in Super Grow OS, each value labelled with its data source"
                    width={976}
                    height={378}
                    unoptimized
                    loading="lazy"
                    className="h-auto w-full"
                  />
                </div>
              </li>
            ) : null}
          </ul>
        </section>

        <section id="control" aria-labelledby="control-title" className="sg-line border-t px-5 py-24 md:py-32">
          <div className="mx-auto max-w-6xl">
            <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
              <h2 id="control-title" className="sg-title text-4xl font-semibold md:text-6xl">
                Autonomous.
                <br />
                <span className="sg-gradient">Always in your control.</span>
              </h2>
              <p className="sg-muted max-w-sm text-lg leading-relaxed">
                Hand over the work, not the keys. Permissions, budgets and pauses are plain rules in code, never left
                to an AI&apos;s judgement.
              </p>
            </div>
            <ul className="mt-16 grid gap-10 md:grid-cols-3">
              {GUARDRAILS.map((g, i) => {
                const Icon = GUARDRAIL_ICONS[i] ?? ShieldCheck;
                return (
                  <li key={g.title} className="sg-card p-8">
                    <span className="sg-icon">
                      <Icon className="size-5" aria-hidden="true" />
                    </span>
                    <h3 className="mt-6 text-lg font-semibold">{g.title}</h3>
                    <p className="sg-muted mt-2 text-[15px] leading-relaxed">{g.body}</p>
                  </li>
                );
              })}
            </ul>
          </div>
        </section>

        <section id="faq" aria-labelledby="faq-title" className="sg-line border-t px-5 py-24 md:py-32">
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
          <div className="sg-card sg-cta mx-auto max-w-6xl px-6 py-20 text-center md:py-28">
            <h2 id="cta-title" className="sg-title mx-auto max-w-4xl text-4xl font-semibold md:text-6xl">
              Stop chasing marketing.
              <br />
              <span className="sg-gradient">Start growing.</span>
            </h2>
            <p className="sg-muted mx-auto mt-5 max-w-md text-lg">
              Set up your business in four short steps. You approve what goes out.
            </p>
            <a href={SIGN_IN} className="sg-btn sg-btn-primary mt-10 h-12 px-7 text-[15px]">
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
