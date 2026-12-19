import { Button, InlineAlert } from "@mos/ui";
import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { redirect } from "next/navigation";

import { readSession } from "@/lib/auth";
import {
  FAQS,
  FEATURES,
  GUARDRAILS,
  SITE_DESCRIPTION,
  SITE_NAME,
  SITE_TITLE,
  STEPS,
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

function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight text-fg" aria-label={`${SITE_NAME} home`}>
      <svg viewBox="0 0 32 32" className="size-7" aria-hidden="true">
        <rect width="32" height="32" rx="8" className="fill-accent" />
        <path d="M7 22 L13 16 L17 19 L25 11 M19 11 H25 V17" className="stroke-accent-fg" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="whitespace-nowrap text-sm sm:text-base">{SITE_NAME}</span>
    </Link>
  );
}

function Screenshot({
  src,
  alt,
  width,
  height,
  eager = false,
}: {
  src: string;
  alt: string;
  width: number;
  height: number;
  eager?: boolean;
}) {
  return (
    <figure className="overflow-hidden rounded-xl border border-border bg-surface shadow-lg">
      <Image
        src={src}
        alt={alt}
        width={width}
        height={height}
        unoptimized
        loading={eager ? "eager" : "lazy"}
        fetchPriority={eager ? "high" : "auto"}
        sizes="(min-width: 1024px) 960px, 100vw"
        className="h-auto w-full"
      />
    </figure>
  );
}

export default async function Landing({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  if (await readSession()) redirect("/o");
  const { error } = await searchParams;
  return (
    <>
      <script
        type="application/ld+json"
        // Structured data for search engines; jsonLd escapes "<" so it cannot close the tag.
        dangerouslySetInnerHTML={{ __html: jsonLd(structuredData(siteUrl())) }}
      />
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4">
        Skip to content
      </a>
      <header className="sticky top-0 z-10 border-b border-border bg-surface/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
          <Logo />
          <nav aria-label="Main" className="hidden items-center gap-6 text-sm text-fg-muted md:flex">
            <a href="#how-it-works" className="hover:text-fg">How it works</a>
            <a href="#features" className="hover:text-fg">Features</a>
            <a href="#control" className="hover:text-fg">Control</a>
            <a href="#faq" className="hover:text-fg">FAQ</a>
          </nav>
          <div className="flex items-center gap-2">
            <Button asChild variant="ghost" size="sm">
              <a href={SIGN_IN}>Sign in</a>
            </Button>
            <Button asChild size="sm">
              <a href={SIGN_IN}>Get started</a>
            </Button>
          </div>
        </div>
      </header>

      <main id="main">
        {error ? (
          <div className="mx-auto mt-6 max-w-6xl px-4">
            <InlineAlert tone="danger" title="Sign-in did not complete">
              Please try again.
            </InlineAlert>
          </div>
        ) : null}

        <section aria-labelledby="hero-title" className="mx-auto max-w-6xl px-4 pb-16 pt-16 text-center md:pt-24">
          <p className="mx-auto mb-4 w-fit rounded-full border border-border bg-surface px-3 py-1 text-xs font-medium text-fg-muted">
            AI marketing software for growing businesses
          </p>
          <h1 id="hero-title" className="mx-auto max-w-3xl text-4xl font-semibold tracking-tight text-fg md:text-6xl">
            Your AI marketing team, working inside your rules
          </h1>
          <p className="mx-auto mt-6 max-w-2xl text-lg text-fg-muted">
            {SITE_NAME} researches your market, plans your calendar, writes your content, publishes it, runs your ads and
            reports the results. You set the goals, the budget and what needs your approval.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Button asChild size="lg">
              <a href={SIGN_IN}>Get started</a>
            </Button>
            <Button asChild size="lg" variant="secondary">
              <a href="#how-it-works">See how it works</a>
            </Button>
          </div>
          <div className="mx-auto mt-14 max-w-5xl">
            <Screenshot
              src="/landing/setup-goals.webp"
              alt="Super Grow OS guided setup: choosing marketing goals such as more sales, more enquiries and showing up in Google search"
              width={1600}
              height={1125}
              eager
            />
          </div>
        </section>

        <section id="how-it-works" aria-labelledby="how-title" className="border-y border-border bg-surface py-20">
          <div className="mx-auto max-w-6xl px-4">
            <h2 id="how-title" className="text-center text-3xl font-semibold tracking-tight text-fg md:text-4xl">
              How {SITE_NAME} works
            </h2>
            <p className="mx-auto mt-4 max-w-2xl text-center text-fg-muted">
              From a blank start to a running marketing plan in four steps.
            </p>
            <ol className="mt-12 grid gap-6 md:grid-cols-4">
              {STEPS.map((step, i) => (
                <li key={step.title} className="rounded-lg border border-border bg-surface-muted p-6">
                  <span className="flex size-8 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent">
                    {i + 1}
                  </span>
                  <h3 className="mt-4 font-semibold text-fg">{step.title}</h3>
                  <p className="mt-2 text-sm text-fg-muted">{step.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="features" aria-labelledby="features-title" className="py-20">
          <div className="mx-auto max-w-6xl px-4">
            <h2 id="features-title" className="text-center text-3xl font-semibold tracking-tight text-fg md:text-4xl">
              A whole marketing department in one app
            </h2>
            <p className="mx-auto mt-4 max-w-2xl text-center text-fg-muted">
              Specialist AI agents for research, planning, writing, publishing, search, email, WhatsApp, ads and
              reporting, working from one shared picture of your business.
            </p>
            <ul className="mt-12 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
              {FEATURES.map((f) => (
                <li key={f.title} className="rounded-lg border border-border bg-surface p-6 shadow-xs">
                  <h3 className="font-semibold text-fg">{f.title}</h3>
                  <p className="mt-2 text-sm text-fg-muted">{f.body}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section aria-labelledby="numbers-title" className="border-y border-border bg-surface py-20">
          <div className="mx-auto grid max-w-6xl items-center gap-12 px-4 lg:grid-cols-2">
            <div>
              <h2 id="numbers-title" className="text-3xl font-semibold tracking-tight text-fg md:text-4xl">
                Results you can check, not guess
              </h2>
              <p className="mt-4 text-fg-muted">
                Numbers come from your own connected accounts and are calculated in code from a fixed list of
                formulas, never made up by an AI.
              </p>
              <ul className="mt-6 space-y-3 text-sm text-fg">
                <li>Every number shows where it came from and opens the records behind it.</li>
                <li>Missing data shows as unavailable, never as zero.</li>
                <li>Practice data is clearly labelled and never mixed with real results.</li>
                <li>A post counts as published only when the platform confirms it.</li>
              </ul>
            </div>
            <Screenshot
              src="/landing/kpi-trend.webp"
              alt="Weekly website sessions chart in Super Grow OS, with each value labelled by its data source"
              width={976}
              height={378}
            />
          </div>
        </section>

        <section id="control" aria-labelledby="control-title" className="py-20">
          <div className="mx-auto max-w-6xl px-4">
            <h2 id="control-title" className="text-center text-3xl font-semibold tracking-tight text-fg md:text-4xl">
              Autonomous, but always under your control
            </h2>
            <p className="mx-auto mt-4 max-w-2xl text-center text-fg-muted">
              The AI does the work. The rules that keep it safe are plain code that you configure.
            </p>
            <div className="mt-12 grid items-start gap-12 lg:grid-cols-2">
              <ul className="grid gap-6 sm:grid-cols-2">
                {GUARDRAILS.map((g) => (
                  <li key={g.title}>
                    <h3 className="font-semibold text-fg">{g.title}</h3>
                    <p className="mt-2 text-sm text-fg-muted">{g.body}</p>
                  </li>
                ))}
              </ul>
              <Screenshot
                src="/landing/home-dark.webp"
                alt="Super Grow OS home screen in dark mode, showing approvals waiting, AI status with a pause control, and setup progress"
                width={1280}
                height={800}
              />
            </div>
          </div>
        </section>

        <section id="faq" aria-labelledby="faq-title" className="border-t border-border bg-surface py-20">
          <div className="mx-auto max-w-3xl px-4">
            <h2 id="faq-title" className="text-center text-3xl font-semibold tracking-tight text-fg md:text-4xl">
              Frequently asked questions
            </h2>
            <div className="mt-10 divide-y divide-border rounded-lg border border-border">
              {FAQS.map((f) => (
                <details key={f.question} className="group p-5">
                  <summary className="cursor-pointer list-none font-medium text-fg">
                    <h3 className="inline">{f.question}</h3>
                  </summary>
                  <p className="mt-3 text-sm text-fg-muted">{f.answer}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <section aria-labelledby="cta-title" className="py-20">
          <div className="mx-auto max-w-4xl rounded-xl bg-accent px-6 py-14 text-center">
            <h2 id="cta-title" className="text-3xl font-semibold tracking-tight text-accent-fg md:text-4xl">
              Put your marketing on autopilot, safely
            </h2>
            <p className="mx-auto mt-4 max-w-xl text-accent-fg">
              Set up your business in four short steps. You stay in charge of every rule.
            </p>
            <div className="mt-8 flex justify-center">
              <Button asChild size="lg" variant="secondary">
                <a href={SIGN_IN}>Get started</a>
              </Button>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-border py-10">
        <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-4 text-sm text-fg-muted md:flex-row">
          <Logo />
          <p>
            © {new Date().getFullYear()} {SITE_NAME}. AI marketing software that works inside your rules.
          </p>
        </div>
      </footer>
    </>
  );
}
