import { Check, CirclePlus, Globe } from "lucide-react";

import { BrandGlyph } from "@/components/brand-mark";

import { ChannelLogo } from "@/components/channel-logo";
import { SITE_NAME } from "@/lib/site";
import { DEMANDS, EVERYWHERE, HUB, PROOF, monthYear, type StoryChannel } from "@/lib/site-story";

/**
 * The problem told in detail, then the matching fix (owner, 2026-12-20: "Problem and then
 * matching solutions. That's what will win them."). Words in lib/site-story.ts; looks in
 * packages/ui/src/css/landing-story.css; scroll motion in packages/ui/src/css/landing-motion.css (the design library). Drawn on the server.
 */

/**
 * One mark per channel, all flat and drawn at the same size, so they read as one set (owner,
 * 2026-12-20: "the logos should be higher resolution and similar"). Official logos where the
 * brand has one; a flat globe for your website and a plus for "and more".
 */
function Mark({ c, size }: { c: StoryChannel; size: number }) {
  if (c.logo) return <ChannelLogo channel={c.logo} size={size} className="sgs-mark" />;
  if (c.icon === "globe") return <Globe size={size} strokeWidth={1.7} className="sgs-mark sgs-mark-web" aria-hidden="true" />;
  return <CirclePlus size={size} strokeWidth={1.7} className="sgs-mark sgs-mark-more" aria-hidden="true" />;
}

/** "Your customers are everywhere": every channel, and what each one asks of you. Pinned. */
export function EverywhereSection() {
  return (
    <section id="problem" aria-labelledby="everywhere-title" className="sgs-everywhere sgm-pin2 px-5 pt-28 md:pt-36">
      <div className="sgm-pin2-stage mx-auto max-w-6xl text-center">
        <p className="sg-eyebrow">The problem</p>
        <h2 id="everywhere-title" className="sgm-p2-title sg-title mt-4 text-4xl font-semibold sm:text-5xl md:text-7xl">
          Your customers are <span className="sg-gradient">everywhere.</span>
        </h2>
        <ul className="sgs-cloud mx-auto mt-12 max-w-4xl" aria-label="Places your customers are">
          {EVERYWHERE.map((c, i) => (
            <li key={c.name} className="sgs-chip sgm-p2-chip" style={{ "--i": i } as React.CSSProperties}>
              <Mark c={c} size={52} />
              <span>{c.name}</span>
            </li>
          ))}
        </ul>
        <p className="sgs-demands mx-auto mt-12 max-w-4xl">
          <span className="sgm-p2-lead">Every channel demands </span>
          {DEMANDS.map((d, i) => (
            <span key={d} className="sgs-demand sgm-p2-demand" style={{ "--i": i } as React.CSSProperties}>
              {d}
              {i < DEMANDS.length - 2 ? ", " : i === DEMANDS.length - 2 ? " and " : "."}
            </span>
          ))}
        </p>
        <p className="sgm-p2-end sg-title mt-10 text-2xl font-semibold md:text-4xl">
          And when the month ends, <span className="sg-gradient">what actually worked?</span>
        </p>
      </div>
    </section>
  );
}

/** Public research on how stretched marketing is, from the biggest companies to the smallest. */
export function ProofSection() {
  return (
    <section aria-labelledby="proof-title" className="mx-auto max-w-6xl px-5 pt-24 md:pt-32">
      <div className="mx-auto max-w-3xl text-center">
        <h2 id="proof-title" className="sgm-head sg-title text-3xl font-semibold sm:text-4xl md:text-5xl">
          Even big marketing teams can&apos;t keep up.
        </h2>
        <p className="sgm-head sg-muted mx-auto mt-5 max-w-xl text-lg leading-relaxed">
          Here is what the research says.
        </p>
      </div>
      <ul className="sgm-stagger mx-auto mt-12 grid max-w-4xl gap-4 md:grid-cols-2 md:gap-6">
        {PROOF.map((p) => (
          <li key={p.says} className="sgs-proof sg-rise">
            <div className="sgs-proof-head">
              <span className="sgs-badge" style={{ background: p.badge.color }} aria-hidden="true">
                {p.badge.initials}
              </span>
              <span>
                <span className="sgs-badge-name">{p.who ? p.who.split(",")[0] : p.publisher.split(",")[0]}</span>
                <span className="sgs-badge-role">{p.who ? p.who.split(",").slice(1).join(",").trim() : "Research"}</span>
              </span>
            </div>
            <blockquote cite={p.url}>
              <p className="sgs-proof-says">
                {p.says.split(/(\d+%)/).map((part, i) =>
                  /^\d+%$/.test(part) ? (
                    <span key={i} className="sgs-fig">
                      {part}
                    </span>
                  ) : (
                    part
                  ),
                )}
              </p>
            </blockquote>
            <p className="sgs-proof-source">
              <a href={p.url} target="_blank" rel="noopener noreferrer" className="sg-link">
                {p.publisher}, {p.title}
              </a>
              <span>
                {" "}
                · {monthYear(p.date)} · {p.sample}
              </span>
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The fix: the app in the middle, every channel it reaches around it. */
export function HubSection() {
  return (
    <section id="fix" aria-labelledby="hub-title" className="px-5 pt-24 md:pt-32">
      <div className="mx-auto max-w-4xl text-center">
        <p className="sg-eyebrow">There&apos;s a calmer way</p>
        <h2 id="hub-title" className="sgm-zoom sg-title mt-4 text-4xl font-semibold sm:text-5xl md:text-7xl">
          Meet <span className="sg-gradient">{SITE_NAME}.</span>
        </h2>
        <p className="sgm-head sg-title mx-auto mt-6 max-w-3xl text-2xl font-semibold md:text-3xl">
          An AI marketing team that does the daily work for you.
        </p>
        <p className="sgm-head sg-muted mx-auto mt-5 max-w-2xl text-lg leading-relaxed md:text-xl">
          Your entire marketing department, working as one. One goal. One budget. One AI-powered team that plans,
          creates, publishes, advertises and measures.
        </p>
      </div>
      <div className="sgs-hub sgm-hub mx-auto mt-14 max-w-5xl">
        <div className="sgs-hub-ring sgm-ring">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="sgs-hub-lines" aria-hidden="true">
            {LIVE.map((h, i) => {
              const [x, y] = hubLineEnd(i, LIVE.length);
              return <line key={h.name} x1="50" y1="50" x2={x} y2={y} className="sgs-hub-line" />;
            })}
          </svg>
          <ul aria-label="Works today" className="sgs-hub-live">
          {LIVE.map((h, i) => {
            const [x, y] = hubPoint(i, LIVE.length, INNER);
            return (
              <li
                key={h.name}
                className="sgs-hub-node sgm-hub-node"
                style={{ left: `${x}%`, top: `${y}%`, "--i": i } as React.CSSProperties}
              >
                <span className="sgs-hub-upright">
                  <span className="sgs-hub-mark">
                    <Mark c={h} size={48} />
                    <span className="sgs-hub-check" aria-hidden="true">
                      <Check className="size-3" strokeWidth={3.5} />
                    </span>
                  </span>
                  <span className="sgs-hub-name">{h.name}</span>
                </span>
              </li>
            );
          })}
          </ul>
        </div>
        <div className="sgs-hub-core">
          <BrandGlyph id="sgs-hub-glyph" size={64} />
          <span>{SITE_NAME}</span>
        </div>
        <p className="sgs-hub-soon-title">Coming soon</p>
        <ul aria-label="Coming soon" className="sgs-hub-soon sgm-ring-back">
          {SOON.map((h, i) => {
            const [x, y] = hubPoint(i, SOON.length, OUTER);
            return (
              <li
                key={h.name}
                className="sgs-hub-node sgs-hub-node-soon sgm-hub-soon"
                style={{ left: `${x}%`, top: `${y}%`, "--i": i } as React.CSSProperties}
              >
                <span className="sgs-hub-upright">
                  <span className="sgs-hub-mark">
                    <Mark c={h} size={30} />
                  </span>
                  <span className="sgs-hub-name">{h.name}</span>
                </span>
              </li>
            );
          })}
        </ul>
      </div>
      <p className="sgs-hub-key sg-muted mx-auto mt-6 text-center">
        <span className="sgs-hub-check sgs-hub-check-key" aria-hidden="true">
          <Check className="size-3" strokeWidth={3.5} />
        </span>
        Works today. The outer ring is coming soon.
      </p>
      <p className="sgm-head sg-title mx-auto mt-14 max-w-4xl text-center text-3xl font-semibold md:text-5xl">
        You run the business.
        <br />
        <span className="sg-gradient">{SITE_NAME} runs the marketing.</span>
      </p>
    </section>
  );
}

const LIVE = HUB.filter((h) => !h.soon);
const SOON = HUB.filter((h) => h.soon);

/** The two rings, as radii in percent of the stage: channels that work today, then the rest. */
/** Both are circles on the 16 by 12 stage (so they can turn): the side radius is 12/16 of the top one. */
const INNER: [number, number] = [21, 28];
const OUTER: [number, number] = [34.5, 46];

/**
 * Where a line to channel `i` stops: short of the logo, so the line meets its edge and does not
 * run through it. The stage is 16 by 12 (landing-story.css); the logo's half-width plus a small
 * gap is about 4.5% of the stage's width.
 */
function hubLineEnd(i: number, n: number): [number, number] {
  const [x, y] = hubPoint(i, n, INNER);
  const dx = (x - 50) * 16;
  const dy = (y - 50) * 12;
  const length = Math.hypot(dx, dy);
  const keep = Math.max(0, (length - 4.5 * 16) / length);
  return [Math.round((50 + (x - 50) * keep) * 10) / 10, Math.round((50 + (y - 50) * keep) * 10) / 10];
}

/** Points on an ellipse around the centre, starting at the top, in percent of the stage. */
function hubPoint(i: number, n: number, [rx, ry]: [number, number]): [number, number] {
  const a = -Math.PI / 2 + (i * 2 * Math.PI) / n;
  return [Math.round((50 + rx * Math.cos(a)) * 10) / 10, Math.round((50 + ry * Math.sin(a)) * 10) / 10];
}
