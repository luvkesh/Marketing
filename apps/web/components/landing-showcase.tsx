import { Carousel } from "@mos/ui";
import { CalendarX2, KeyRound, MessageCircleMore, MoonStar, Users, type LucideIcon } from "lucide-react";
import Image from "next/image";
import type { ReactNode } from "react";

import { Icon3D } from "@/components/landing-art";
import type { Art } from "@/lib/site";
import { POWERS, TEAM, TEAM_POINTS, VERSUS, stats, type Versus } from "@/lib/site-showcase";
import { JOURNEY, type JourneyStep } from "@/lib/site-story";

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
          An army of experts.
          <br />
          <span className="sg-gold">Each one a master of its craft.</span>
        </h2>
        <p className="sg-night-sub mx-auto mt-6 max-w-2xl text-lg leading-relaxed md:text-xl">
          Don&apos;t hire a marketing team. Switch one on: {TEAM.length} AI specialists, each with a job, all working
          together around the clock.
        </p>
      </div>

      {/* Wide screens see the whole team at once, nothing to press (2026-12-27 redo). Phones
          keep the library's left/right carousel, one 3D superhero per specialist. Lazy pictures
          in the hidden one are never fetched. */}
      <ul className="sgs-cast mx-auto mt-14 hidden max-w-6xl md:grid" aria-label="Your AI team">
        {TEAM.map((t) => (
          <li key={t.role} className="sgs-cast-member">
            <Image
              src={`/art/heroes/${t.hero}.webp`}
              alt=""
              width={280}
              height={280}
              unoptimized
              loading="lazy"
              className="sgs-cast-art"
            />
            <p className="mos-hero-card-name">{t.role}</p>
            <p className="mos-hero-card-job">{t.does}</p>
          </li>
        ))}
        <li className="sgs-cast-member">
          <span className="sgs-cast-art grid place-items-center">
            <Icon3D name="badge-check" size={120} />
          </span>
          <p className="mos-hero-card-name">And you</p>
          <p className="mos-hero-card-job">The boss. Nothing goes out against your rules.</p>
        </li>
      </ul>
      <Carousel label="Your AI team" previousLabel="Previous specialist" nextLabel="Next specialist" className="mos-carousel-on-dark -mx-5 mt-10 md:hidden">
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

/** One part of a step: a small label, its line, and a working example of the app's screen. */
export function Chapter({
  art,
  eyebrow,
  title,
  children,
}: {
  art: Art;
  eyebrow: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <article className="sg-chapter" data-art={art}>
      {/* The audio tour and the tests find this id, so it sits on the words, not the whole part. */}
      <header id={`feature-${art}`} className="mx-auto max-w-4xl scroll-mt-24 text-center">
        <p className="sgm-head sg-eyebrow">{eyebrow}</p>
        <h3 className="sgm-zoom sg-title mx-auto mt-4 max-w-3xl text-3xl font-semibold md:text-5xl">{title}</h3>
      </header>
      <div className="sgm-tilt mx-auto mt-12 max-w-5xl md:mt-14">{children}</div>
    </article>
  );
}

/** A step's label, title and what the film says under it. `left` sets it beside an example. */
export function StoryStepHead({ step, light = false, left = light }: { step: JourneyStep; light?: boolean; left?: boolean }) {
  return (
    <div className={left ? "" : "mx-auto max-w-4xl text-center"}>
      <p className={`sgm-head flex items-center gap-3 ${left ? "" : "justify-center"}`}>
        <span className="sg-num" aria-hidden="true">
          {String(JOURNEY.indexOf(step) + 1).padStart(2, "0")}
        </span>
        <span className={`sg-eyebrow ${light ? "sg-eyebrow-light" : ""}`}>{step.label}</span>
      </p>
      <h2
        id={`step-${step.id}-title`}
        className={`sgm-zoom sg-title mt-4 font-semibold ${left ? "text-4xl md:text-5xl" : "text-4xl md:text-6xl"} ${light ? "sg-title-light" : ""}`}
      >
        {step.title}
      </h2>
      <p className={`mt-5 text-lg leading-relaxed ${light ? "sg-cta-sub" : "sg-muted"} ${left ? "" : "mx-auto max-w-2xl md:text-xl"}`}>
        {step.lead}
      </p>
    </div>
  );
}

/**
 * One of the four steps. With `head` false the step's head goes inside its explainer (beside the
 * example) instead of above it.
 */
export function StoryStep({
  step,
  className = "",
  head = true,
  children,
}: {
  step: JourneyStep;
  className?: string;
  head?: boolean;
  children: ReactNode;
}) {
  return (
    <div id={`step-${step.id}`} className={`sg-story-step pt-16 ${className}`} data-step={step.id}>
      {head ? <StoryStepHead step={step} /> : null}
      {children}
    </div>
  );
}

/** The words beside an example: a small label, its line and a sentence under it. */
export function ExplainerHead({
  id,
  eyebrow,
  title,
  lead,
}: {
  id: string;
  eyebrow: string;
  title: ReactNode;
  lead?: string;
}) {
  return (
    <header id={id} className="scroll-mt-28">
      <p className="sgm-head sg-eyebrow">{eyebrow}</p>
      <h3 className="sgm-zoom sg-title mt-3 text-3xl font-semibold md:text-4xl">{title}</h3>
      {lead ? <p className="sg-muted mt-4 text-lg leading-relaxed">{lead}</p> : null}
    </header>
  );
}

/** The wider set of tools, as a moving montage of the app's own pages. */
export function PowersGrid() {
  return (
    <section id="more" aria-labelledby="more-title" className="sg-sky sg-sky-b px-5 py-24 md:py-32">
      <div className="mx-auto max-w-3xl text-center">
        <h2 id="more-title" className="sgm-zoom sg-title text-4xl font-semibold sm:text-5xl md:text-6xl">
          And many more.
          <br />
          <span className="sg-gradient">Pictures, short videos and ads, all handled.</span>
        </h2>
        <p className="sg-muted mx-auto mt-6 max-w-2xl text-lg leading-relaxed md:text-xl">
          That&apos;s just scratching the surface: {stats()[1]?.value} tools. Everything your marketing department needs, already built in and already
          talking to each other. From SEO and competitor intelligence to reviews, leads, customer conversations,
          trends and analytics.
        </p>
      </div>
      <div className="sg-marquee sg-montage mx-auto max-w-6xl">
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
/** The old way's line icons, one per line, struck through like the words beside them. */
const WAS: Record<Versus["was"], LucideIcon> = {
  people: Users,
  logins: KeyRound,
  chasing: MessageCircleMore,
  missed: CalendarX2,
  stopped: MoonStar,
};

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
            {VERSUS.map((v) => {
              const Was = WAS[v.was];
              return (
                <li key={v.before} className="sg-versus-row">
                  <span className="sg-cross" aria-hidden="true">
                    <Was className="size-4" strokeWidth={2.2} />
                  </span>
                  {v.before}
                </li>
              );
            })}
          </ul>
        </div>
        <div className="sg-versus sg-versus-new sgm-from-right">
          <h3 className="sg-versus-head">Marketing on autopilot</h3>
          <ul className="mt-6 flex flex-col gap-5">
            {VERSUS.map((v) => (
              <li key={v.after} className="sg-versus-row">
                <Icon3D name={v.icon} size={30} className="sg-versus-icon" />
                {v.after}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

/**
 * A frosted bar of the four steps that stays under the header while they scroll by (like
 * monday.com's product tabs). Where the browser has scroll timelines, the step on screen is lit
 * (landing-motion.css); everywhere else it is a plain set of links.
 */
export function ChapterNav() {
  return (
    <nav aria-label="The four steps" className="sgm-chapnav">
      <ol>
        {JOURNEY.map((s, i) => (
          <li key={s.id}>
            <a href={`#step-${s.id}`} data-step={s.id}>
              <span className="sgm-chapnav-n" aria-hidden="true">
                {String(i + 1).padStart(2, "0")}
              </span>
              {s.label}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}
