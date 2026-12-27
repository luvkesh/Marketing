import { Check } from "lucide-react";

import { BrandLogo } from "@/components/brand-mark";

import { ChannelLogo, PlainTile } from "@/components/channel-logo";
import { SITE_NAME } from "@/lib/site";
import { HUB, MONDAY, PROOF, monthYear, type StoryChannel } from "@/lib/site-story";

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
  if (c.logo) return <ChannelLogo channel={c.logo} size={size} tile className="sgs-mark" />;
  return <PlainTile kind={c.icon === "globe" ? "web" : "more"} size={size} className="sgs-mark" />;
}

/**
 * The problem, as one ordinary Monday (2026-12-27 redo): the owner's day fills up channel by
 * channel as the visitor scrolls, beside the words that say it. Readable at a glance, no
 * pressing needed. It also says "your customers are everywhere" without a section of its own.
 */
export function ProblemSection() {
  return (
    <section id="problem" aria-labelledby="pain-title" className="px-5 pt-28 md:pt-36">
      <div className="sgs-problem mx-auto max-w-6xl">
        <div className="sgs-problem-words">
          <p className="sgm-head sg-eyebrow">The problem</p>
          <h2 id="pain-title" className="sgm-zoom sg-title mt-4 text-4xl font-semibold sm:text-5xl md:text-6xl">
            Marketing <span className="sg-gradient">never stops.</span>
          </h2>
          <p className="sgm-head sg-muted mt-6 text-lg leading-relaxed md:text-xl">
            Your customers are on Instagram, Facebook, Google, WhatsApp, YouTube and your website. Each one wants
            something different, every single day: a post here, a reply there, an ad to watch, a page to fix.
          </p>
          <p className="sgm-head sg-title mt-6 text-xl font-semibold md:text-2xl">
            And when the month ends, <span className="sg-gradient">what actually worked?</span>
          </p>
        </div>
        <figure className="sgs-monday" aria-labelledby="monday-title">
          <figcaption className="sgs-monday-head">
            <span id="monday-title">A normal Monday</span>
            <span className="sgd-example">Example</span>
          </figcaption>
          <ol className="sgm-stagger sgs-monday-list">
            {MONDAY.map((m) => (
              <li key={m.time} className="sgs-monday-row sg-rise">
                <span className="sgs-monday-time">{m.time}</span>
                <Mark c={m.channel} size={30} />
                <span className="sgs-monday-task">
                  <b>{m.channel.name}</b>
                  {m.task}
                </span>
              </li>
            ))}
          </ol>
          <p className="sgs-monday-end">Tomorrow, it all starts again.</p>
        </figure>
      </div>
    </section>
  );
}

/** Public research on how stretched marketing is, from the biggest companies to the smallest. */
export function ProofSection() {
  return (
    <section aria-labelledby="proof-title" className="mx-auto max-w-6xl px-5 pt-20 md:pt-28">
      <div className="mx-auto max-w-3xl text-center">
        <h2 id="proof-title" className="sgm-head sg-title text-3xl font-semibold sm:text-4xl md:text-5xl">
          It&apos;s not just you.
        </h2>
        <p className="sgm-head sg-muted mx-auto mt-5 max-w-xl text-lg leading-relaxed">
          Even big marketing teams can&apos;t keep up. Here is what the research says.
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
        <h2 id="hub-title" className="sgm-reveal sg-title mt-4 text-4xl font-semibold sm:text-5xl md:text-7xl">
          Meet <span className="sg-gradient">{SITE_NAME}.</span>
        </h2>
        <p className="sgm-head sg-title mx-auto mt-6 max-w-3xl text-2xl font-semibold md:text-3xl">
          An AI marketing team that does the daily work for you.
        </p>
        <p className="sgm-head sg-muted mx-auto mt-5 max-w-2xl text-lg leading-relaxed md:text-xl">
          One place for every channel you use. One goal, one budget, and one team of AI specialists that plans,
          writes, publishes, advertises and measures, while you get on with the business.
        </p>
      </div>
      <div className="sgs-hub sgm-hub mx-auto mt-14 max-w-5xl">
        <div className="sgs-hub-ring sgm-ring">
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
                    <Mark c={h} size={56} />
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
          <BrandLogo id="sgs-hub-logo" className="mos-logo sgs-hub-logo" />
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
                    <Mark c={h} size={36} />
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
      {/* Facebook and Instagram post through Meta's own API (PR 592), which first needs Meta's
          review of the app for businesses outside its own team: said plainly, not hidden. */}
      <p className="sg-muted mx-auto mt-2 max-w-2xl text-center text-sm">
        Facebook and Instagram post for you once you sign in with Meta. Posting opens to every business as soon as Meta
        has reviewed the app.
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


/** Points on an ellipse around the centre, starting at the top, in percent of the stage. */
function hubPoint(i: number, n: number, [rx, ry]: [number, number]): [number, number] {
  const a = -Math.PI / 2 + (i * 2 * Math.PI) / n;
  return [Math.round((50 + rx * Math.cos(a)) * 10) / 10, Math.round((50 + ry * Math.sin(a)) * 10) / 10];
}
