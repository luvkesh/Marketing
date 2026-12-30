import { CalendarX2, KeyRound, MessageCircleMore, MoonStar, Users, type LucideIcon } from "lucide-react";
import Image from "next/image";
import type { ReactNode } from "react";

import { Icon3D } from "@/components/landing-art";
import type { Art } from "@/lib/site";
import { AGENT_COUNT, CHIEF, MORE_AGENTS, POWERS, TEAM, VERSUS, stats, type Versus } from "@/lib/site-showcase";
import { JOURNEY, type JourneyStep } from "@/lib/site-story";

/**
 * The landing page's showcase sections (owner, 2026-12-19: market the features "in a much
 * grander way"). Words and counts come from lib/site-showcase.ts; styles are in
 * app/landing.css under "Showcase". Drawn on the server; only the team carousel's two buttons use script.
 */

/**
 * The AI team as one black tile, in the order the work flows (owner, 2026-12-30: "You, Chief
 * MO, AI Team"): you at the top, Chief MO under you, and the team Chief MO runs under that,
 * a picture and a name each. What each one does is in the picture's alt text.
 */
export function TeamBand() {
  return (
    <section id="team" aria-labelledby="team-title" className="sgt sgt-dark">
      <p className="sgt-eyebrow">Your AI team</p>
      <h2 id="team-title" className="sgm-head sgt-title">
        An army of experts.
      </h2>
      <p className="sgt-sub">
        {AGENT_COUNT} AI agents, led by {CHIEF.role}. Each a master of its craft, working around the clock.
      </p>
      <ol className="sgt-chain" aria-label="Who does what">
        <li className="sgt-chain-step">
          <span className="sgt-chain-art">
            <Icon3D name="badge-check" size={96} />
          </span>
          <span className="sgt-chain-name">You</span>
          <span className="sgt-chain-job">Set the goals and approve.</span>
        </li>
        <li className="sgt-chain-step">
          <span className="sgt-chain-art sgt-chain-lead">
            <Image src={`/art/heroes/${CHIEF.hero}.webp`} alt="" width={280} height={280} unoptimized loading="lazy" />
          </span>
          <span className="sgt-chain-name">{CHIEF.role}</span>
          <span className="sgt-chain-job">Takes your asks and runs the team.</span>
        </li>
        <li className="sgt-chain-step sgt-chain-team">
          <span className="sgt-chain-name">The AI team</span>
          <ul className="sgt-cast" aria-label="The AI team">
            {TEAM.map((t) => (
              <li key={t.role}>
                <Image
                  src={`/art/heroes/${t.hero}.webp`}
                  alt={`${t.role}: ${t.does}`}
                  width={280}
                  height={280}
                  unoptimized
                  loading="lazy"
                  className="sgt-cast-art"
                />
                <span aria-hidden="true">{t.role}</span>
              </li>
            ))}
          </ul>
          <p className="sgt-chain-name mt-10 text-base">And {MORE_AGENTS.length} more</p>
          <ul className="sgt-tools sgt-tools-dark mt-4" aria-label={`And ${MORE_AGENTS.length} more`}>
            {MORE_AGENTS.map((m) => (
              <li key={m.id}>
                {m.name}
                {m.soon ? <span className="sgt-chain-job">{m.soon}</span> : null}
              </li>
            ))}
          </ul>
        </li>
      </ol>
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
