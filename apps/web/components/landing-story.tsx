import { Check } from "lucide-react";

import { BrandLogo } from "@/components/brand-mark";

import { ChannelLogo, PlainTile } from "@/components/channel-logo";
import { SITE_NAME } from "@/lib/site";
import { HUB, MONDAY, PROOF, monthYear, type Proof, type StoryChannel } from "@/lib/site-story";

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
 * The problem as one tile (2026-12-29, Apple-style redo): a label, the headline, one line, and
 * an ordinary Monday filling up channel by channel. The Monday says "your customers are
 * everywhere" without a paragraph of its own.
 */
export function ProblemSection() {
  return (
    <section id="problem" aria-labelledby="pain-title" className="sgt sgt-soft">
      <p className="sgm-head sgt-eyebrow">The problem</p>
      <h2 id="pain-title" className="sgm-zoom sgt-title">
        Marketing never stops.
      </h2>
      <p className="sgm-head sgt-sub">Every channel wants something, every day. And when the month ends, what actually worked?</p>
      <figure className="sgs-monday sgt-visual" aria-labelledby="monday-title">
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
    </section>
  );
}

/** "Adobe, Content demand research · June 2025 · More than 1,600 marketers", linked to the source. */
function Source({ p }: { p: Proof }) {
  return (
    <p className="sgt-note">
      {p.who ? `${p.who}. ` : ""}
      <a href={p.url} target="_blank" rel="noopener noreferrer" className="sg-link">
        {p.publisher}, {p.title}
      </a>
      {" "}
      · {monthYear(p.date)} · {p.sample}
    </p>
  );
}

/**
 * Public research on how stretched marketing is, as two dark tiles side by side: one big
 * figure, one short quote, each with its source in small print.
 */
export function ProofSection() {
  const [figure, quote] = PROOF;
  const big = figure?.says.match(/\d+%/)?.[0];
  return (
    <section aria-labelledby="proof-title">
      <div className="sgt-lead">
        <h2 id="proof-title" className="sgm-head sgt-title">
          It&apos;s not just you.
        </h2>
        <p className="sgm-head sgt-sub">Even big marketing teams can&apos;t keep up.</p>
      </div>
      <div className="sgt-pair">
        {figure && big ? (
          <blockquote cite={figure.url} className="sgt sgt-dark">
            <p className="sgt-eyebrow">{figure.publisher}</p>
            <p className="sgt-fig" aria-hidden="true">
              {big}
            </p>
            <p className="sgt-sub">
              <span className="sr-only">{big} </span>
              {figure.says.replace(big, "").trim()}
            </p>
            <Source p={figure} />
          </blockquote>
        ) : null}
        {quote ? (
          <blockquote cite={quote.url} className="sgt sgt-dark">
            <p className="sgt-eyebrow">{quote.publisher}</p>
            <p className="sgt-quote">{quote.says}</p>
            <Source p={quote} />
          </blockquote>
        ) : null}
      </div>
    </section>
  );
}

/** The fix: the app in the middle, every channel it reaches around it. */
export function HubSection() {
  return (
    <section id="fix" aria-labelledby="hub-title" className="sgt">
      <p className="sgt-eyebrow">There&apos;s a calmer way</p>
      <h2 id="hub-title" className="sgm-reveal sgt-title">
        Meet {SITE_NAME}.
      </h2>
      <p className="sgm-head sgt-sub">One AI team for every channel you use. You run the business. It runs the marketing.</p>
      <div className="sgs-hub sgm-hub sgt-visual">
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
      {/* Facebook and Instagram post through Meta's own API (PR 592), which first needs Meta's
          review of the app for businesses outside its own team: said plainly, not hidden. */}
      <p className="sgs-hub-key sgt-note">
        <span className="sgs-hub-check sgs-hub-check-key" aria-hidden="true">
          <Check className="size-3" strokeWidth={3.5} />
        </span>
        Works today. The outer ring is coming soon. Facebook and Instagram post for you once Meta has reviewed the app.
        Answering comments and messages on your real accounts, and running ads on them, are coming soon too.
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
