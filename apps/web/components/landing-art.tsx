import Image from "next/image";

import type { Art } from "@/lib/site";

/**
 * Animated illustrations for the landing page: drawn in HTML and CSS (app/landing.css), so they
 * stay sharp at any size, weigh almost nothing and loop like short videos. They show what each
 * part of the product does; they are not screenshots and hold no real data.
 */

export function Icon3D({ name, size = 64, className = "" }: { name: string; size?: number; className?: string }) {
  return (
    <Image
      src={`/art/icons/${name}.webp`}
      alt=""
      width={size}
      height={size}
      unoptimized
      loading="lazy"
      className={`sg-3d ${className}`}
      aria-hidden="true"
    />
  );
}

function PlanArt() {
  const filled: Record<number, string> = { 2: "a", 4: "b", 8: "c", 10: "a", 13: "b", 16: "c", 19: "a", 22: "b", 24: "c", 26: "a" };
  return (
    <div className="sg-window">
      <div className="sg-window-bar">
        <span>This month</span>
        <span className="sg-tag">Planned for you</span>
      </div>
      <div className="sg-cal">
        {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => (
          <span key={`h${i}`} className="sg-cal-head">
            {d}
          </span>
        ))}
        {Array.from({ length: 28 }, (_, i) => {
          const kind = filled[i];
          return (
            <span key={i} className="sg-cal-cell">
              <span className="sg-cal-day">{i + 1}</span>
              {kind ? (
                <span className={`sg-cal-chip sg-chip-${kind}`} style={{ animationDelay: `${(i % 10) * 0.25}s` }} />
              ) : null}
            </span>
          );
        })}
      </div>
    </div>
  );
}

function CreateArt() {
  return (
    <div className="sg-window">
      <div className="sg-window-bar">
        <span>New post</span>
        <span className="sg-tag">Your voice</span>
      </div>
      <div className="sg-create">
        <div className="sg-create-image" />
        <div className="sg-type">
          <span className="sg-type-line" style={{ animationDelay: "0s" }} />
          <span className="sg-type-line sg-w-80" style={{ animationDelay: "0.8s" }} />
          <span className="sg-type-line sg-w-60" style={{ animationDelay: "1.6s" }} />
        </div>
        <div className="sg-badges">
          <span className="sg-badge sg-pop" style={{ animationDelay: "2.4s" }}>
            ✓ On brand
          </span>
          <span className="sg-badge sg-pop" style={{ animationDelay: "2.8s" }}>
            ✓ Claims checked
          </span>
        </div>
      </div>
    </div>
  );
}

function PublishArt() {
  const channels = ["Social", "Website", "Email", "WhatsApp"];
  return (
    <div className="sg-publish">
      <svg viewBox="0 0 460 300" className="sg-wires" preserveAspectRatio="none" aria-hidden="true">
        {[
          [70, 50],
          [390, 50],
          [70, 250],
          [390, 250],
        ].map(([x, y]) => (
          <line key={`${x}-${y}`} x1="230" y1="150" x2={x} y2={y} className="sg-wire" />
        ))}
      </svg>
      <div className="sg-publish-core">
        <Icon3D name="rocket" size={56} />
        <span>Your post</span>
      </div>
      {channels.map((c, i) => (
        <div key={c} className={`sg-node sg-node-${i}`}>
          <span className="sg-node-card sg-pop" style={{ animationDelay: `${0.6 + i * 0.6}s` }}>
            {c} <b>✓</b>
          </span>
        </div>
      ))}
    </div>
  );
}

function AdsArt() {
  return (
    <div className="sg-window">
      <div className="sg-window-bar">
        <span>Ad spend this month</span>
        <span className="sg-tag">Auto-optimising</span>
      </div>
      <div className="sg-ads">
        <div className="sg-meter">
          <span className="sg-meter-fill" />
          <span className="sg-meter-limit">
            <span>Your limit</span>
          </span>
        </div>
        <div className="sg-bars">
          {[38, 52, 46, 64, 58, 72, 80].map((h, i) => (
            <span key={i} className="sg-bar" style={{ height: `${h}%`, animationDelay: `${i * 0.15}s` }} />
          ))}
        </div>
        <span className="sg-badge sg-pop sg-badge-strong" style={{ animationDelay: "2.2s" }}>
          ✓ Limit holds. Nothing overspent.
        </span>
      </div>
    </div>
  );
}

function ResultsArt() {
  return (
    <div className="sg-window">
      <div className="sg-window-bar">
        <span>Website visits</span>
        <span className="sg-tag">Source: your accounts</span>
      </div>
      <svg viewBox="0 0 400 200" className="sg-chart" aria-hidden="true">
        <defs>
          <linearGradient id="sg-area" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#9b72cb" stopOpacity="0.35" />
            <stop offset="1" stopColor="#9b72cb" stopOpacity="0" />
          </linearGradient>
          <linearGradient id="sg-stroke" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="#4285f4" />
            <stop offset="0.5" stopColor="#9b72cb" />
            <stop offset="1" stopColor="#d96570" />
          </linearGradient>
        </defs>
        {[40, 90, 140].map((y) => (
          <line key={y} x1="0" x2="400" y1={y} y2={y} className="sg-gridline" />
        ))}
        <path
          className="sg-area"
          d="M0 170 L50 150 L100 155 L150 120 L200 125 L250 90 L300 80 L350 50 L400 30 L400 200 L0 200 Z"
          fill="url(#sg-area)"
        />
        <path
          className="sg-line"
          d="M0 170 L50 150 L100 155 L150 120 L200 125 L250 90 L300 80 L350 50 L400 30"
          fill="none"
          stroke="url(#sg-stroke)"
          strokeWidth="4"
          strokeLinecap="round"
          strokeLinejoin="round"
          pathLength={1}
        />
        <circle className="sg-dot-end" cx="400" cy="30" r="7" fill="#d96570" />
      </svg>
    </div>
  );
}

const ARTS: Record<Art, () => React.JSX.Element> = {
  plan: PlanArt,
  create: CreateArt,
  publish: PublishArt,
  ads: AdsArt,
  results: ResultsArt,
};

export function FeatureArt({ art, icon }: { art: Art; icon: string }) {
  const Art = ARTS[art];
  return (
    <div className={`sg-stage sg-stage-${art}`}>
      <Icon3D name={icon} size={112} className="sg-float sg-stage-icon" />
      <Art />
    </div>
  );
}

export function ControlArt() {
  return (
    <div className="sg-stage sg-stage-control">
      <Icon3D name="shield-check" size={112} className="sg-float sg-stage-icon" />
      <div className="sg-window">
        <div className="sg-window-bar">
          <span>AI controls</span>
          <span className="sg-tag sg-tag-live">Autopilot on</span>
        </div>
        <div className="sg-controls">
          {[
            ["Publish posts", true],
            ["Optimise ads", true],
            ["Change budgets", false],
          ].map(([label, on]) => (
            <div key={String(label)} className="sg-control-row">
              <span>{label}</span>
              <span className="sg-control-mode">{on ? "On its own" : "Ask me first"}</span>
              <span className={`sg-switch ${on ? "sg-switch-on" : ""}`}>
                <span />
              </span>
            </div>
          ))}
          <div className="sg-pause">
            <span className="sg-pause-dot" />
            Pause everything
          </div>
        </div>
      </div>
    </div>
  );
}
