import { Carousel } from "@mos/ui";
import { X } from "lucide-react";
import Image from "next/image";

import { Icon3D } from "@/components/landing-art";
import { FEATURES, type Feature } from "@/lib/site";
import { POWERS, STEPS, TEAM, TEAM_POINTS, VERSUS, stats } from "@/lib/site-showcase";

/**
 * The landing page's showcase sections (owner, 2026-12-19: market the features "in a much
 * grander way"). Words and counts come from lib/site-showcase.ts; styles are in
 * app/landing.css under "Showcase". Drawn on the server; only the team carousel's two buttons use script.
 */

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
          {TEAM.length} AI specialists. Each with a job. All working together, around the clock.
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

      <div className="mx-auto mt-16 max-w-4xl text-center md:mt-20">
        <h3 className="sgm-head sg-title sg-title-light text-3xl font-semibold md:text-5xl">
          <span className="sg-gold">{stats()[1]?.value} powerful tools.</span> One connected system.
        </h3>
        <ul className="sgm-stagger mt-10 flex flex-wrap justify-center gap-3 md:gap-4">
          {TEAM_POINTS.map((t, i) => (
            <li key={t} className="sg-guard sg-rise">
              <Icon3D name={POINT_ICONS[i] ?? "badge-check"} size={40} />
              <span>{t}</span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

const POINT_ICONS = ["alarm-clock", "shield-check", "circle-pause"];

/** One job: its number and name, its one line, and a working example of the app's screen. */
export function Chapter({ index, feature, children }: { index: number; feature: Feature; children: React.ReactNode }) {
  return (
    <article className="sg-chapter" data-art={feature.art}>
      {/* The audio tour centres this id on the screen, so it sits on the words, not the whole chapter. */}
      <header id={`feature-${feature.art}`} className="mx-auto max-w-4xl scroll-mt-24 text-center">
        <p className="sgm-head flex items-center justify-center gap-3">
          <span className="sg-num" aria-hidden="true">
            {String(index + 1).padStart(2, "0")}
          </span>
          <span className="sg-eyebrow">{feature.eyebrow}</span>
        </p>
        <h3 className="sgm-zoom sg-title mx-auto mt-5 max-w-3xl text-3xl font-semibold md:text-5xl">{feature.title}</h3>
      </header>
      <div className="sgm-tilt mx-auto mt-12 max-w-5xl md:mt-14">{children}</div>
    </article>
  );
}

/** The wider set of tools, as a moving montage of the app's own pages. */
export function PowersGrid() {
  return (
    <section id="more" aria-labelledby="more-title" className="sg-sky sg-sky-b px-5 py-24 md:py-32">
      <div className="mx-auto max-w-3xl text-center">
        <h2 id="more-title" className="sgm-zoom sg-title text-4xl font-semibold sm:text-5xl md:text-6xl">
          And that&apos;s just
          <br />
          <span className="sg-gradient">scratching the surface.</span>
        </h2>
        <p className="sg-muted mx-auto mt-6 max-w-2xl text-lg leading-relaxed md:text-xl">
          {stats()[1]?.value} tools. Everything your marketing department needs, already built in and already
          talking to each other. From SEO and competitor intelligence to reviews, leads, customer conversations,
          trends and analytics.
        </p>
      </div>
      <div className="sg-marquee sg-montage mx-auto mt-14 max-w-6xl">
        <ul className="sg-marquee-track">
          {[...POWERS, ...POWERS].map((p, i) => (
            <li key={`${p.title}-${i}`} aria-hidden={i >= POWERS.length ? true : undefined} className="sg-montage-tile">
              <Icon3D name={p.icon} size={72} />
              <span className="sg-montage-title">{p.title}</span>
              <span className="sg-montage-body">{p.body}</span>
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

/** Getting started as one flow down the page: each step leads into the next. */
const STEP_WORDS = ["First", "Then", "And you're live"];

export function StepsSection() {
  return (
    <section id="start" aria-labelledby="start-title" className="mx-auto max-w-6xl px-5 pt-24 md:pt-32">
      <div className="mx-auto max-w-3xl text-center">
        <h2 id="start-title" className="sgm-head sg-title text-4xl font-semibold sm:text-5xl md:text-6xl">
          Getting started is <span className="sg-gradient">simple.</span>
        </h2>
      </div>
      <ol className="sg-flow sgm-flow mt-16 md:mt-20">
        {STEPS.map((s, i) => (
          <li key={s.title} className="sg-flow-step">
            <span className="sg-flow-dot" aria-hidden="true" />
            <div className="sg-flow-words sgm-head">
              <p className="sg-eyebrow">{STEP_WORDS[i] ?? ""}</p>
              <h3 className="sg-title mt-3 text-3xl font-semibold md:text-4xl">{s.title}</h3>
              <p className="sg-muted mt-3 text-lg leading-relaxed">{s.body}</p>
            </div>
            <Image
              src={s.shot}
              alt={s.alt}
              width={1200}
              height={600}
              unoptimized
              loading="lazy"
              className="sg-flow-shot sgm-tilt"
            />
          </li>
        ))}
      </ol>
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
