import { Check } from "lucide-react";

import {
  PACK_VALID_MONTHS,
  SITE_CREDIT_COSTS,
  SITE_PACKS,
  SITE_PLANS,
  grouped,
  gstPercent,
  rupees,
} from "@/lib/site-pricing";

const SIGN_IN = "/auth/login";

function Line({ children }: { children: React.ReactNode }) {
  return (
    <li className="flex items-start gap-3">
      <Check className="mt-1 size-4 shrink-0" strokeWidth={3} aria-hidden="true" />
      <span>{children}</span>
    </li>
  );
}

/**
 * Prices on the landing page: the three monthly plans and pay as you go, from the approved
 * price list (lib/site-pricing.ts). Paying online is not built yet, and the page says so.
 */
export function PricingSection() {
  return (
    <section id="pricing" aria-labelledby="pricing-title" className="mx-auto max-w-6xl px-5 pt-24 md:pt-32">
      <div className="mx-auto max-w-3xl text-center">
        <p className="sg-eyebrow">Pricing</p>
        <h2 id="pricing-title" className="sgm-head sg-title mt-3 text-4xl font-semibold sm:text-5xl md:text-6xl">
          A whole marketing team, for less than <span className="sg-gradient">one hire.</span>
        </h2>
        <p className="sg-muted mt-5 text-lg leading-relaxed">
          Pay monthly, or only for what you use. Prices are in rupees, before {gstPercent()} GST.
        </p>
      </div>

      <ul className="mt-14 grid gap-5 md:grid-cols-3">
        {SITE_PLANS.map((p) => (
          <li key={p.key} className={`${p.lead ? "sg-frame" : "sg-card"} flex flex-col rounded-[28px] p-8`}>
            <h3 className="text-xl font-semibold">{p.name}</h3>
            <p className="sg-muted mt-2 min-h-12 text-[15px] leading-snug">{p.line}</p>
            <p className="mt-6">
              <span className="sg-title text-5xl font-semibold">{rupees(p.priceMonthMinor)}</span>
              <span className="sg-muted text-base"> a month</span>
            </p>
            <p className="mt-4 text-[15px] font-semibold">{grouped(p.creditsMonth)} credits every month</p>
            <ul className="mt-6 flex-1 space-y-3 text-[15px] leading-snug">
              <Line>
                {p.brands} {p.brands === 1 ? "brand" : "brands"}, {p.seats} people
              </Line>
              <Line>Up to {p.postsMonth} posts going out a month</Line>
              {p.adds.map((a) => (
                <Line key={a}>{a}</Line>
              ))}
            </ul>
            <a href={SIGN_IN} className={`sg-btn ${p.lead ? "sg-btn-primary" : "sg-btn-ghost"} mt-8 h-12 px-6 text-base`}>
              Get started
            </a>
          </li>
        ))}
      </ul>

      <div className="sg-card mt-5 grid gap-8 p-8 md:grid-cols-[1fr_1.3fr] md:items-center">
        <div>
          <h3 className="text-xl font-semibold">Pay as you go</h3>
          <p className="sg-muted mt-2 text-[15px] leading-relaxed">
            No monthly fee. Buy credits, ask for work when you need it, and use them within {PACK_VALID_MONTHS}{" "}
            months. One brand, one person; work on a schedule comes with the monthly plans.
          </p>
        </div>
        <ul className="grid gap-3 sm:grid-cols-3">
          {SITE_PACKS.map((k) => (
            <li key={k.key} className="sg-pill rounded-3xl p-5 text-center">
              <p className="sg-title text-3xl font-semibold">{rupees(k.priceMinor)}</p>
              <p className="sg-muted mt-1 text-sm">{grouped(k.credits)} credits</p>
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-10 text-center">
        <p className="sg-muted text-sm">What credits buy</p>
        <ul className="mt-4 flex flex-wrap justify-center gap-2">
          {SITE_CREDIT_COSTS.map((c) => (
            <li key={c.action} className="sg-chip">
              {c.label}: {grouped(c.credits)}
            </li>
          ))}
          <li className="sg-chip">Publishing and reading results: free</li>
        </ul>
        <p className="sg-dim mx-auto mt-6 max-w-2xl text-sm leading-relaxed">
          Paying online is opening soon. Until then, get started and we set up your plan with you. Ad spend and
          WhatsApp message fees are paid by you to Google and Meta directly, with nothing added by us.
        </p>
      </div>
    </section>
  );
}
