import { Button } from "@mos/ui";
import { ArrowRight } from "lucide-react";
import Image from "next/image";

import { Icon3D } from "@/components/landing-art";
import {
  ENTERPRISE,
  PACK_VALID_MONTHS,
  SITE_CREDIT_COSTS,
  SITE_PACKS,
  SITE_PLANS,
  type SiteLine,
  coinStack,
  contactEmail,
  grouped,
  gstPercent,
  rupees,
} from "@/lib/site-pricing";

// The sign-in page, with every way to sign in (Google, Apple, Microsoft, company sign-in),
// not the email sign-in straight away.
// After signing in: the business used last, or the only one, else the list (app/o/opening.ts).
const SIGN_IN = "/sign-in?returnTo=%2Fo%3Fopen%3D1";

function Lines({ lines }: { lines: readonly SiteLine[] }) {
  return (
    <>
      {lines.map((l) => (
        <li key={l.text} className="flex items-center gap-3">
          <Icon3D name={`sm/${l.icon}`} size={30} className="shrink-0" />
          <span>{l.text}</span>
        </li>
      ))}
    </>
  );
}

/** One stack of coins, as tall as the credits: gold for thousands, silver for quarters of one. */
function CoinStack({ credits, width }: { credits: number; width: number }) {
  const stack = coinStack(credits, width);
  return (
    <Image
      src={stack.src}
      alt=""
      width={width}
      height={stack.height}
      unoptimized
      loading="lazy"
      className="sg-3d shrink-0"
      aria-hidden="true"
    />
  );
}

/**
 * Prices on the landing page: the three monthly plans, Enterprise and pay as you go, from the
 * approved price list (lib/site-pricing.ts). Paying online is not built yet, and the page
 * says so.
 */
export function PricingSection() {
  const contact = contactEmail();
  return (
    <section id="pricing" aria-labelledby="pricing-title" className="mx-auto max-w-6xl px-5 pt-24 md:pt-32">
      <div className="mx-auto max-w-3xl text-center">
        <Icon3D name="coins" size={96} className="sg-float mx-auto" />
        <p className="sg-eyebrow mt-4">Pricing</p>
        <h2 id="pricing-title" className="sgm-head sg-title mt-3 text-4xl font-semibold sm:text-5xl md:text-6xl">
          A whole marketing team, for less than <span className="sg-gradient">one hire.</span>
        </h2>
        <p className="sg-muted mt-5 text-lg leading-relaxed">
          Pay monthly, or only for what you use. Prices are in rupees, before {gstPercent()} GST.
        </p>
      </div>

      {/* Three side by side from 1024px; on a portrait tablet a card was too narrow for its price and coins. */}
      <ul className="sgt-swipe mt-14 grid gap-5 lg:grid-cols-3" aria-label="Plans">
        {SITE_PLANS.map((p) => (
          <li
            key={p.key}
            className={`${p.popular ? "sg-frame" : "sg-card overflow-visible"} relative flex flex-col rounded-[28px] p-8`}
          >
            {p.popular ? (
              <span className="sg-tag absolute right-7 top-0 -translate-y-1/2 px-6! py-2! text-base! tracking-wide">
                Popular
              </span>
            ) : null}
            <h3 className="flex items-center gap-3 text-2xl font-semibold">
              <Icon3D name={p.icon} size={44} />
              {p.name}
            </h3>
            <p className="sg-muted mt-3 min-h-12 text-[0.9375rem] leading-snug">{p.line}</p>
            <div className="mt-4 flex min-h-28 items-end justify-between gap-4">
              <div>
                <p className="sg-title whitespace-nowrap text-5xl font-semibold">{rupees(p.priceMonthMinor)}</p>
                <p className="sg-muted mt-1 text-base">a month</p>
                <p className="mt-3 text-[0.9375rem] font-semibold">{grouped(p.creditsMonth)} credits every month</p>
              </div>
              <CoinStack credits={p.creditsMonth} width={48} />
            </div>
            <ul className="mt-6 flex-1 space-y-3 text-[0.9375rem] leading-snug">
              <Lines
                lines={[
                  {
                    icon: "users",
                    text: `${p.brands} ${p.brands === 1 ? "brand" : "brands"}, ${p.seats} people`,
                  },
                  { icon: "calendar", text: `Up to ${p.postsMonth} posts going out a month` },
                  ...p.adds,
                ]}
              />
            </ul>
            {p.popular ? (
              // The library's filled button: emerald with a gold rim (owner, 2026-12-20).
              <Button asChild size="lg" className="mt-8 h-14 rounded-full text-base font-semibold">
                <a href={SIGN_IN}>
                  Get started <ArrowRight className="size-4" aria-hidden="true" />
                </a>
              </Button>
            ) : (
              <a href={SIGN_IN} className="sg-btn sg-btn-primary mt-8 h-14 px-6 text-base font-semibold">
                Get started <ArrowRight className="size-4" aria-hidden="true" />
              </a>
            )}
          </li>
        ))}
      </ul>

      <div className="mt-5 grid gap-5 md:grid-cols-2">
        <div className="sg-card flex flex-col p-8">
          <h3 className="flex items-center gap-3 text-2xl font-semibold">
            <Icon3D name="wallet" size={44} />
            Pay as you go
          </h3>
          <p className="sg-muted mt-2 text-[0.9375rem] leading-relaxed">
            No monthly fee. Buy credits, ask for work when you need it, and use them within {PACK_VALID_MONTHS}{" "}
            months. One brand, one person; work on a schedule comes with the monthly plans.
          </p>
          <ul className="mt-6 grid flex-1 grid-cols-3 gap-1 min-[400px]:gap-3">
            {SITE_PACKS.map((k) => (
              <li key={k.key} className="flex min-w-0 flex-col items-center justify-end py-5 text-center min-[400px]:px-2">
                <CoinStack credits={k.credits} width={48} />
                <p className="sg-title mt-2 text-lg font-semibold whitespace-nowrap min-[400px]:text-2xl">{rupees(k.priceMinor)}</p>
                <p className="sg-muted mt-1 text-sm">{grouped(k.credits)} credits</p>
              </li>
            ))}
          </ul>
          <a href={SIGN_IN} className="sg-btn sg-btn-primary mt-8 h-14 px-6 text-base font-semibold">
            Get started <ArrowRight className="size-4" aria-hidden="true" />
          </a>
        </div>

        <div className="sg-card flex flex-col p-8">
          <h3 className="flex items-center gap-3 text-2xl font-semibold">
            <Icon3D name={ENTERPRISE.icon} size={44} />
            {ENTERPRISE.name}
          </h3>
          <p className="sg-muted mt-2 text-[0.9375rem] leading-relaxed">{ENTERPRISE.line}</p>
          <ul className="mt-6 flex-1 space-y-3 text-[0.9375rem] leading-snug">
            <Lines lines={ENTERPRISE.adds} />
          </ul>
          <a
            href={`mailto:${contact}?subject=${encodeURIComponent("Enterprise plan")}`}
            className="sg-btn sg-btn-primary mt-8 h-14 px-6 text-base font-semibold"
          >
            Contact us <ArrowRight className="size-4" aria-hidden="true" />
          </a>
        </div>
      </div>

      <div className="mt-10 text-center">
        <p className="sg-muted text-sm">What credits buy</p>
        <ul className="mt-4 flex flex-wrap justify-center gap-2">
          {SITE_CREDIT_COSTS.map((c) => (
            <li key={c.action} className="sg-chip inline-flex items-center gap-2">
              <Icon3D name={`sm/${c.icon}`} size={24} />
              {c.label}: {grouped(c.credits)}
            </li>
          ))}
          <li className="sg-chip inline-flex items-center gap-2">
            <Icon3D name="sm/gift" size={24} />
            Publishing and reading results: free
          </li>
        </ul>
        <p className="sg-dim mx-auto mt-6 max-w-2xl text-sm leading-relaxed">
          Paying online is opening soon. Until then, get started and we set up your plan with you. Ad spend and
          WhatsApp message fees are paid by you to Google and Meta directly, with nothing added by us.
        </p>
      </div>
    </section>
  );
}
