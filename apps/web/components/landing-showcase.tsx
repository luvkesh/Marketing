import { Carousel } from "@mos/ui";
import { ArrowRight, X } from "lucide-react";
import Image from "next/image";

import { Icon3D } from "@/components/landing-art";
import { FEATURES, type Art } from "@/lib/site";
import { PROBLEMS } from "@/lib/site-story";
import { CHANNELS, CHAPTERS, POWERS, SAYING, STEPS, TEAM, VERSUS, stats } from "@/lib/site-showcase";

/**
 * The landing page's showcase sections (owner, 2026-12-19: market the features "in a much
 * grander way"). Words and counts come from lib/site-showcase.ts; styles are in
 * app/landing.css under "Showcase". Drawn on the server; only the team carousel's two buttons use script.
 */

/** A moving line of the accounts the app connects with. The second copy only fills the loop. */
export function ChannelStrip() {
  return (
    <section aria-labelledby="channels-title" className="px-5 pt-16 md:pt-20">
      <h2 id="channels-title" className="sg-dim text-center text-sm font-medium">
        Connects with the accounts you already use
      </h2>
      <div className="sg-marquee mx-auto mt-6 max-w-5xl">
        <ul className="sg-marquee-track">
          {CHANNELS.map((c) => (
            <li key={c}>{c}</li>
          ))}
          {CHANNELS.map((c) => (
            <li key={`again-${c}`} aria-hidden="true">
              {c}
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

/** The AI team on a dark, gold-lit band, with the product's own counts underneath. */
export function TeamBand() {
  return (
    <section id="team" aria-labelledby="team-title" className="sg-night mt-28 px-5 py-24 md:mt-36 md:py-32">
      <div className="mx-auto max-w-4xl text-center">
        <p className="sg-eyebrow sg-eyebrow-gold">Your AI team</p>
        <h2 id="team-title" className="sgm-head sg-title sg-title-light mt-4 text-4xl font-semibold sm:text-5xl md:text-7xl">
          Don&apos;t hire a marketing team.
          <br />
          <span className="sg-gold">Switch one on.</span>
        </h2>
        <p className="sg-night-sub mx-auto mt-6 max-w-2xl text-lg leading-relaxed md:text-xl">
          {TEAM.length} AI specialists, each with one job, working together around the clock.
        </p>
      </div>

      {/* A left/right carousel from the design library: one 3D superhero per specialist. */}
      <Carousel label="Your AI team" previousLabel="Previous specialist" nextLabel="Next specialist" className="mos-carousel-on-dark -mx-5 mt-10 md:mt-14">
        {TEAM.map((t) => (
          <li key={t.role} className="mos-carousel-slide">
            <div className="mos-hero-card">
              <Image
                src={`/art/heroes/${t.hero}.webp`}
                alt=""
                width={560}
                height={560}
                unoptimized
                loading="lazy"
                className="mos-hero-card-art"
              />
              <p className="mos-hero-card-name">{t.role}</p>
              <p className="mos-hero-card-job">{t.does}</p>
            </div>
          </li>
        ))}
        <li className="mos-carousel-slide">
          <div className="mos-hero-card">
            <span className="grid aspect-square w-full place-items-center">
              <Icon3D name="badge-check" size={168} />
            </span>
            <p className="mos-hero-card-name">And you</p>
            <p className="mos-hero-card-job">The boss. Nothing goes out against your rules.</p>
          </div>
        </li>
      </Carousel>

      <div className="mx-auto max-w-6xl">
        <dl className="sg-stats mt-16 grid grid-cols-2 gap-y-10 md:mt-20 md:grid-cols-4">
          {stats().map((s) => (
            <div key={s.label} className="flex flex-col-reverse text-center">
              <dt className="sg-stat-label">{s.label}</dt>
              <dd className="sg-stat-value">{s.value}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

/** The line above the chapters: each phrase lights up as it scrolls through the screen. */
export function Saying() {
  return (
    <p className="sg-saying mx-auto mt-10 max-w-5xl text-center" aria-label={SAYING.join(" ")}>
      {SAYING.map((s, i) => (
        <span key={s} className={i === SAYING.length - 1 ? "sg-saying-last" : ""} aria-hidden="true">
          {s}{" "}
        </span>
      ))}
    </p>
  );
}

/** One feature chapter: number, title, a big line, the interactive example, three details. */
export function Chapter({
  index,
  feature,
  children,
}: {
  index: number;
  feature: { eyebrow: string; title: string; body: string; icon: string; art: Art };
  children: React.ReactNode;
}) {
  const chapter = CHAPTERS[feature.art];
  return (
    <article className="sg-chapter" data-art={feature.art}>
      {/* The audio tour centres this id on the screen, so it sits on the words, not the whole chapter. */}
      <header id={`feature-${feature.art}`} className="mx-auto max-w-4xl scroll-mt-24 text-center">
        <p className="sgm-head sgs-problem mb-8">
          <span className="sgs-problem-tag">The problem</span>
          {PROBLEMS[feature.art]}
        </p>
        <div className="sgm-head">
          <Icon3D name={feature.icon} size={104} className="sg-float mx-auto" />
        </div>
        <p className="sgm-head mt-6 flex items-center justify-center gap-3">
          <span className="sg-num" aria-hidden="true">
            {String(index + 1).padStart(2, "0")}
          </span>
          <span className="sg-eyebrow">{feature.eyebrow}</span>
        </p>
        <h3 className="sgm-head sg-chapter-title mt-4">{feature.title}</h3>
        <p className="sgm-zoom sg-title sg-chapter-lead mt-3">
          {chapter.lead.map((line) => (
            <span key={line}>{line} </span>
          ))}
        </p>
        <p className="sgm-head sg-muted mx-auto mt-6 max-w-2xl text-lg leading-relaxed md:text-xl">{feature.body}</p>
      </header>
      <div className="sgm-tilt mx-auto mt-12 max-w-5xl md:mt-14">{children}</div>
      <ul className="sgm-stagger mx-auto mt-10 grid max-w-5xl gap-4 md:mt-12 md:grid-cols-3 md:gap-6">
        {chapter.details.map((d) => (
          <li key={d.title} className="sg-detail sg-rise">
            <Icon3D name={d.icon} size={64} className="sg-detail-icon" />
            <h4 className="sg-detail-title">{d.title}</h4>
            <p className="sg-detail-body">{d.body}</p>
          </li>
        ))}
      </ul>
    </article>
  );
}

/** The wider set of tools, as a grid of cards with two wide ones. */
export function PowersGrid() {
  return (
    <section id="more" aria-labelledby="more-title" className="sg-sky sg-sky-b px-5 py-24 md:py-32">
      <div className="mx-auto max-w-6xl">
        <div className="mx-auto max-w-3xl text-center">
          <p className="sg-eyebrow">And much more</p>
          <h2 id="more-title" className="sgm-zoom sg-title mt-4 text-4xl font-semibold sm:text-5xl md:text-6xl">
            That was five.
            <br />
            <span className="sg-gradient">There are dozens more.</span>
          </h2>
          <p className="sg-muted mx-auto mt-6 max-w-xl text-lg leading-relaxed">
            Everything a marketing department uses, already built in and already talking to each other.
          </p>
        </div>
        <ul className="sgm-stagger mt-14 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {POWERS.map((p) => (
            <li key={p.title} className={`sg-power sg-rise ${p.wide ? "sg-power-wide sm:col-span-2" : ""}`}>
              <Icon3D name={p.icon} size={p.wide ? 96 : 64} className="sg-power-icon" />
              <div>
                <h3 className="sg-power-title">{p.title}</h3>
                <p className="sg-power-body">{p.body}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

/** Marketing the old way, crossed out, beside the new way. */
export function VersusSection() {
  return (
    <section aria-labelledby="versus-title" className="mx-auto max-w-5xl px-5 py-24 md:py-32">
      <h2 id="versus-title" className="sgm-zoom sg-title text-center text-4xl font-semibold sm:text-5xl md:text-6xl">
        The old way is <span className="sg-gradient">over.</span>
      </h2>
      <div className="mt-14 grid gap-4 md:grid-cols-2 md:gap-6">
        <div className="sg-versus sg-versus-old sgm-from-left">
          <h3 className="sg-versus-head">Marketing before</h3>
          <ul className="mt-6 flex flex-col gap-5">
            {VERSUS.map((v) => (
              <li key={v.before} className="sg-versus-row">
                <span className="sg-cross" aria-hidden="true">
                  <X className="size-3.5" strokeWidth={3} />
                </span>
                {v.before}
              </li>
            ))}
          </ul>
        </div>
        <div className="sg-versus sg-versus-new sgm-from-right">
          <h3 className="sg-versus-head">Marketing on autopilot</h3>
          <ul className="mt-6 flex flex-col gap-5">
            {VERSUS.map((v) => (
              <li key={v.after} className="sg-versus-row">
                <Icon3D name="badge-check" size={30} className="sg-versus-icon" />
                {v.after}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

/** Three steps to start, ending in the sign-up button. */
export function StepsSection({ signIn }: { signIn: string }) {
  return (
    <section id="start" aria-labelledby="start-title" className="mx-auto max-w-6xl px-5 pt-24 md:pt-32">
      <div className="mx-auto max-w-3xl text-center">
        <p className="sg-eyebrow">Getting started</p>
        <h2 id="start-title" className="sgm-head sg-title mt-4 text-4xl font-semibold sm:text-5xl md:text-6xl">
          Three steps. <span className="sg-gradient">Then it runs.</span>
        </h2>
      </div>
      <ol className="sgm-stagger mt-14 grid gap-4 md:grid-cols-3 md:gap-6">
        {STEPS.map((s, i) => (
          <li key={s.title} className="sg-step sg-rise">
            <span className="sg-step-n" aria-hidden="true">
              {i + 1}
            </span>
            <Icon3D name={s.icon} size={88} className="sg-float" />
            <h3 className="mt-5 text-xl font-semibold tracking-tight">{s.title}</h3>
            <p className="sg-muted mt-2 text-[15px] leading-relaxed">{s.body}</p>
          </li>
        ))}
      </ol>
      <div className="mt-12 text-center">
        <a href={signIn} className="sg-btn sg-btn-primary h-14 px-8 text-base">
          Start growing <ArrowRight className="size-4" aria-hidden="true" />
        </a>
      </div>
    </section>
  );
}

/**
 * A frosted bar of the five jobs that stays under the header while the chapters scroll by
 * (like monday.com's product tabs). Where the browser has scroll timelines, the job on
 * screen is lit (landing-motion.css); everywhere else it is a plain set of links.
 */
export function ChapterNav() {
  return (
    <nav aria-label="The five jobs" className="sgm-chapnav">
      <ol>
        {FEATURES.map((f, i) => (
          <li key={f.art}>
            <a href={`#feature-${f.art}`} data-art={f.art}>
              <span className="sgm-chapnav-n" aria-hidden="true">
                {String(i + 1).padStart(2, "0")}
              </span>
              {f.eyebrow}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}
