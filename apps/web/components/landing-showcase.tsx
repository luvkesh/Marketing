import { CalendarX2, KeyRound, MessageCircleMore, MoonStar, Users, type LucideIcon } from "lucide-react";
import { Carousel } from "@mos/ui";
import Image from "next/image";
import type { ReactNode } from "react";

import { Icon3D } from "@/components/landing-art";
import type { Art } from "@/lib/site";
import { AGENT_COUNT, CHIEF, DAY, MORE_AGENTS, POWERS, TEAM, VERSUS, stats, type Versus } from "@/lib/site-showcase";
import { JOURNEY, type JourneyStep } from "@/lib/site-story";

/**
 * The landing page's showcase sections (owner, 2026-12-19: market the features "in a much
 * grander way"). Words and counts come from lib/site-showcase.ts; styles are in
 * app/landing.css under "Showcase". Drawn on the server; only the team carousel's two buttons use script.
 */

/**
 * Chief MO in the middle with the pictured team circling it (owner, 2026-12-30: "Primarily
 * Missions Control"). Sits in the hero. Each spot's angle is set here; the turning is in the
 * library (landing-tiles.css, sgt-mc-*) and stops for visitors who turn motion off.
 */
export function TeamOrbit() {
  return (
    <div className="sgt-mc-orbit">
      <div className="sgt-mc-core">
        <Image src={`/art/heroes/${CHIEF.hero}.webp`} alt={`${CHIEF.role}: ${CHIEF.does}`} width={560} height={560} unoptimized loading="eager" />
      </div>
      <ul className="sgt-mc-ring" aria-label="The AI team">
        {TEAM.map((t, i) => (
          <li key={t.role} className="sgt-mc-spot" style={{ "--a": `${(i * 360) / TEAM.length - 90}deg` } as React.CSSProperties} title={`${t.role}: ${t.does}`}>
            <Image src={`/art/heroes/${t.hero}.webp`} alt={`${t.role}: ${t.does}`} width={280} height={280} unoptimized />
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * The AI team as one black tile (owner, 2026-12-30: "You, Chief MO, AI Team", "why 11 when ...
 * it was 22?!", then "this consumes tooooo much space"): one giant number, the order the work
 * flows in one row, and every agent named. The pictures are in the hero's orbit.
 */
export function TeamBand() {
  const specialists = AGENT_COUNT - 1;
  return (
    <section id="team" aria-labelledby="team-title" className="sgt sgt-dark sgt-mc-team">
      <p className="sgt-mc-count" aria-hidden="true" style={{ "--to": AGENT_COUNT } as React.CSSProperties}>
        <span className="sgt-mc-num">{AGENT_COUNT}</span>
      </p>
      <h2 id="team-title" className="sgm-head sgt-title">
        <span className="sr-only">{AGENT_COUNT} </span>AI agents. One boss: <span className="sgt-mc-you">you.</span>
      </h2>
      <ol className="sgt-mc-flow" aria-label="Who does what">
        <li>
          <Icon3D name="badge-check" size={48} />
          <span>
            <b>You</b>Set the goals and approve.
          </span>
        </li>
        <li className="sgt-mc-flow-chief">
          <Image src={`/art/heroes/${CHIEF.hero}.webp`} alt="" width={160} height={160} unoptimized loading="lazy" />
          <span>
            <b>{CHIEF.role}</b>Takes your asks and runs the team.
          </span>
        </li>
        <li>
          <span className="sgt-mc-faces" aria-hidden="true">
            {TEAM.slice(0, 4).map((t) => (
              <Image key={t.hero} src={`/art/heroes/${t.hero}.webp`} alt="" width={96} height={96} unoptimized loading="lazy" />
            ))}
          </span>
          <span>
            <b>{specialists} specialists</b>Each a master of one craft.
          </span>
        </li>
      </ol>
      <ul className="sgt-mc-names" aria-label={`The ${specialists} specialists`}>
        {TEAM.map((t, i) => (
          <li key={t.role} title={t.does} style={{ "--i": i } as React.CSSProperties}>
            {t.role}
          </li>
        ))}
        {MORE_AGENTS.map((m, i) => (
          <li key={m.id} style={{ "--i": TEAM.length + i } as React.CSSProperties}>
            {m.name}
            {m.soon ? <small>{m.soon}</small> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * One day with the team, swiped through like a row of cards (the "One day" direction's part the
 * owner kept, 2026-12-30). Words in lib/site-showcase.ts (DAY); colours per time of day in the
 * library (sgt-day-*).
 */
export function DayBand() {
  return (
    <section id="day" aria-labelledby="day-title" className="sgt sgt-dark sgt-day">
      <h2 id="day-title" className="sgm-head sgt-title">
        Morning to midnight.
      </h2>
      <p className="sgt-sub">You only step in to say yes.</p>
      <Carousel className="mos-carousel-on-dark sgt-day-row" label="A day with your AI team" previousLabel="Earlier" nextLabel="Later">
        {DAY.map((d) => (
          <li key={d.time} className="mos-carousel-slide">
            <div className={`sgt-day-card sgt-day-${d.sky}`}>
              <p className="sgt-day-time">{d.time}</p>
              <Image src={`/art/heroes/${d.hero}.webp`} alt="" width={280} height={280} unoptimized loading="lazy" />
              <p className="sgt-day-line">
                <b>{d.who}</b> {d.line}
              </p>
            </div>
          </li>
        ))}
      </Carousel>
    </section>
  );
}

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

/** The wider set of tools: one tile, the names only, each with its picture. */
export function PowersGrid() {
  return (
    <section id="more" aria-labelledby="more-title" className="sgt sgt-soft">
      <p className="sgt-eyebrow">And many more</p>
      <h2 id="more-title" className="sgm-zoom sgt-title">
        Pictures, short videos and much more.
      </h2>
      <p className="sgt-sub">{stats()[1]?.value} tools, already built in and already talking to each other.</p>
      <ul className="sgt-tools">
        {POWERS.map((p) => (
          <li key={p.title} title={p.body}>
            <Icon3D name={p.icon} size={28} />
            {p.title}
          </li>
        ))}
      </ul>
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

/**
 * The four steps as one scene: a giant number and two or three words each (owner, 2026-12-31:
 * "better titles. Like Apple.com"). Each step keeps its id and title id, which the audio tour
 * and the step timelines use.
 */
export function FourSteps() {
  return (
    <section id="product" aria-labelledby="step-setup-title" className="sgt sgt-four-scene">
      {/* The tour's first step reads this title; the other three read the scenes that follow. */}
      <h2 id="step-setup-title" className="sgm-zoom sgt-title">
        Four steps.
        <br />
        <span className="sgt-quiet">Then it runs.</span>
      </h2>
      <ol className="sgt-four sgm-stagger">
        {JOURNEY.map((s, i) => (
          <li key={s.id} data-step={s.id} className="sg-rise">
            <span className="sgt-four-n" aria-hidden="true">
              {i + 1}
            </span>
            <h3>{s.title}</h3>
            <p>{s.lead}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

/**
 * How much it does alone, as one big dial whose knob slides from "Suggest only" to "Runs
 * routine work" as the scene scrolls by (one moving part, so phones stay smooth). Without
 * scroll timelines, or with reduced motion, the knob rests on the middle stop.
 */
export function DialScene() {
  return (
    <section id="step-control" aria-labelledby="step-control-title" className="sgt sgt-dark sgt-dial">
      <h2 id="step-control-title" className="sgm-head sgt-title">
        You hold the dial.
      </h2>
      <p className="sgt-sub">Start careful. Hand over more when you trust it.</p>
      <div className="sgt-dial-track" aria-hidden="true">
        <span className="sgt-dial-fill" />
        <span className="sgt-dial-knob" />
      </div>
      <ol className="sgt-dial-stops" aria-label="Three ways to work">
        <li>Suggest only</li>
        <li>Ask me first</li>
        <li>Runs routine work</li>
      </ol>
      <p className="sgt-note mx-auto">Budgets are hard limits. It never spends past them.</p>
    </section>
  );
}
