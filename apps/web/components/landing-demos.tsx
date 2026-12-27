"use client";

import { AiBadge, Button, Field, HintBubble, Input, Orbit, PictureChoice, QuestionCard, ScanChecklist, StepBar, StepRail } from "@mos/ui";
import { ArrowLeft, ArrowRight, Check, CirclePause, Globe, Heart, MessageCircle, Music, Play, RotateCcw, Send } from "lucide-react";
import Image from "next/image";
import { useEffect, useId, useState, type CSSProperties } from "react";

import { ChannelLogo, PlainTile, hasChannelLogo } from "@/components/channel-logo";
import { Icon3D } from "@/components/landing-art";
import { useBeat } from "@/components/landing-explainer";
import {
  BUDGET_DAYS,
  BUDGET_MAX,
  BUDGET_MIN,
  BUDGET_STEP,
  BUSINESSES,
  CONTROL_ROWS,
  DAILY_DAYS,
  DAILY_DAY_NAMES,
  DAILY_POST,
  FORMATS,
  GOALS,
  MODES,
  PAUSED_LINE,
  PROOFS,
  PUBLISH_CHANNELS,
  PUBLISH_STAGES,
  SETUP_ACCOUNTS,
  SETUP_ANSWERS,
  SETUP_GOALS,
  SETUP_READING,
  SETUP_STAGES,
  TONES,
  VOICE_BRIEF,
  VOICE_CHECKS,
  VOICE_SAMPLES,
  MARKETS,
  MARKET_ORIGINAL,
  MARKET_SLIP,
  checkMarketVersion,
  type MarketId,
  exampleSpend,
  examplePlan,
  type PlanItem,
  type PlanPicture,
  type PlanPost,
  mayIncrease,
  publishStage,
  rupees,
  type BusinessId,
  type FormatId,
  type GoalId,
  type ModeId,
  type ToneId,
} from "@/lib/landing-demos";
import type { Art } from "@/lib/site";

/**
 * The landing page's interactive examples (owner, 2026-12-19: "explanation of best features
 * in detail with interactive examples"). Each one lets a visitor try how a part of the app
 * behaves, with made-up content that is labelled "Example". Nothing here calls the app or
 * keeps anything: it is all in the page's own state.
 */

/**
 * Pictures come from the app's own 3D set (public/art/icons), the same ones the menu uses, so
 * the examples look like the product (owner, 2026-12-19: line icons were "too simple").
 */
const OPTION_ICON: Record<string, string> = {
  travel: "compass",
  hotel: "building",
  boutique: "shopping-bag",
  salon: "sparkles",
  sales: "coins",
  enquiries: "messages-square",
  visits: "globe",
  warm: "handshake",
  premium: "star",
  playful: "party-popper",
  instagram: "images",
  email: "mail",
  whatsapp: "message-circle",
  suggest: "lightbulb",
  ask: "bell",
  alone: "rocket",
};

const PLAIN_TILE: Record<string, "web" | "mail" | "ads"> = { Website: "web", Email: "mail", Ads: "ads" };

const PROOF_ICON: Record<string, string> = { visits: "trending-up", cost: "coins", sales: "shopping-bag" };

/** A channel shows its official logo; everything else a 3D picture from the app's set. */
function OptionIcon({ id, size = 24 }: { id: string; size?: number }) {
  if (hasChannelLogo(id)) return <ChannelLogo channel={id} size={size - 4} className="sgd-logo" />;
  const name = OPTION_ICON[id];
  return name ? <Icon3D name={name} size={size} className="sgd-art" /> : null;
}

/** A channel as an app-style tile (library part mos-brand-tile), the same everywhere on the page. */
function ChannelIcon({ name, size = 26 }: { name: string; size?: number }) {
  if (hasChannelLogo(name)) return <ChannelLogo channel={name} size={size - 2} tile className="sgd-logo" />;
  const plain = PLAIN_TILE[name];
  return plain ? <PlainTile kind={plain} size={size - 2} className="sgd-logo" /> : null;
}

function Choice<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: readonly { id: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="sgd-choice">
      <span className="sgd-choice-label" aria-hidden="true">
        {label}
      </span>
      <div className="mos-segmented mos-segmented-wrap">
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            aria-pressed={o.id === value}
            onClick={() => onChange(o.id)}
          >
            <OptionIcon id={o.id} />
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function Window({ title, tag, children }: { title: string; tag?: string; children: React.ReactNode }) {
  return (
    <div className="sg-window sgd-window">
      <div className="sg-window-bar flex-wrap gap-x-3 gap-y-1">
        <span className="min-w-0">{title}</span>
        <span className="sgd-example">{tag ?? "Example"}</span>
      </div>
      {children}
    </div>
  );
}

/* ---------- Plan ---------- */

const WEEKDAYS = ["M", "T", "W", "T", "F", "S", "S"];

function PlanDemo() {
  const [business, setBusiness] = useState<BusinessId>("travel");
  const [goal, setGoal] = useState<GoalId>("sales");
  const plan = examplePlan(business, goal);
  // Until a day is tapped, show the month's carousel or reel first: it shows the most.
  const [tapped, setPicked] = useState<number | null>(null);
  const rich = plan.findIndex((p) => p.format === "carousel");
  const picked = tapped ?? Math.max(0, rich >= 0 ? rich : plan.findIndex((p) => p.format === "reel"));
  const item = plan[Math.min(picked, plan.length - 1)]!;
  const byDay = new Map(plan.map((p, i) => [p.day, i]));
  const choose = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPicked(null);
  };
  // Played by itself (lib/site-explainers.ts EXPLAIN.plan): a month for a travel agency, the
  // same month for a hotel after more enquiries, then one day and why it is there.
  useBeat((beat) => {
    if (beat === 0) {
      setBusiness("travel");
      setGoal("sales");
      setPicked(null);
    } else if (beat === 1) {
      setBusiness("hotel");
      setGoal("enquiries");
      setPicked(null);
    } else {
      const month = examplePlan("hotel", "enquiries");
      const plain = month.findIndex((p) => p.format !== "carousel" && p.format !== "reel" && p.picture);
      setPicked(Math.max(0, plain));
    }
  });
  return (
    <div className="sgd">
      <div className="sgd-controls">
        <Choice label="Your business" options={BUSINESSES} value={business} onChange={choose(setBusiness)} />
        <Choice label="Your goal" options={GOALS} value={goal} onChange={choose(setGoal)} />
      </div>
      <Window title="Your month, planned" tag="Example plan">
        <div className="sgd-plan">
          <div className="sg-cal sgd-cal" key={`${business}-${goal}`}>
            {WEEKDAYS.map((d, i) => (
              <span key={`h${i}`} className="sg-cal-head">
                {d}
              </span>
            ))}
            {Array.from({ length: 28 }, (_, i) => {
              const day = i + 1;
              const index = byDay.get(day);
              if (index === undefined) {
                return (
                  <span key={day} className="sg-cal-cell">
                    <span className="sg-cal-day">{day}</span>
                  </span>
                );
              }
              const p = plan[index]!;
              return (
                <button
                  key={day}
                  type="button"
                  className={p.picture ? "sg-cal-cell sgd-cal-on sgd-cal-has-pic" : "sg-cal-cell sgd-cal-on"}
                  aria-pressed={index === picked}
                  aria-label={`Day ${day}: ${p.channel}, ${p.title}`}
                  style={{ animationDelay: `${index * 90}ms` }}
                  onClick={() => setPicked(index)}
                >
                  {p.picture ? (
                    <>
                      <Image src={p.picture.src} alt="" width={160} height={160} sizes="80px" className="sgd-cal-pic" />
                      <span className="sg-cal-day">{day}</span>
                      <span className="sgd-cal-badge">
                        <ChannelIcon name={p.channel} size={18} />
                      </span>
                    </>
                  ) : (
                    <>
                      <span className="sg-cal-day">{day}</span>
                      <span className="sgd-cal-chip">
                        <ChannelIcon name={p.channel} size={28} />
                      </span>
                    </>
                  )}
                </button>
              );
            })}
          </div>
          <div className="sgd-plan-item" aria-live="polite">
            {item.picture && item.post ? (
              <PlanPostPreview key={`${business}-${goal}-${item.day}`} item={item} picture={item.picture} post={item.post} />
            ) : null}
            <p className="sgd-plan-when">
              <ChannelIcon name={item.channel} />
              Day {item.day} · {item.channel}
            </p>
            <p className="sgd-plan-title">{item.title}</p>
            <p className="sgd-plan-why">
              <b>Why:</b> {item.why}
            </p>
            <p className="sgd-hint">Tap any planned day to see its post. An example business.</p>
          </div>
        </div>
      </Window>
    </div>
  );
}

/**
 * A planned post as its channel shows it: an Instagram or Facebook post, an ad, an email, a
 * WhatsApp message or a website page, with the business's name, the picture, the words on it and
 * its button. All of it is the example business's, never a customer's.
 */
function PlanPostPreview({ item, picture, post }: { item: PlanItem; picture: PlanPicture; post: PlanPost }) {
  if (item.format === "carousel" && item.slides) return <PlanCarousel item={item} picture={picture} post={post} slides={item.slides} />;
  if (item.format === "reel" && item.scenes) return <PlanReel item={item} post={post} scenes={item.scenes} />;
  const kind =
    item.channel === "Email"
      ? "email"
      : item.channel === "WhatsApp"
        ? "chat"
        : item.channel === "Website"
          ? "web"
          : item.channel === "Ads"
            ? "ad"
            : "social";
  const art = (
    <div className={`sgd-post-art sgd-art-${post.look}`}>
      <Image src={picture.src} alt={picture.alt} width={560} height={560} sizes="(min-width: 700px) 300px, 90vw" />
      <PostWords post={post} />
    </div>
  );
  return (
    <figure className={`sgd-post sgd-post-${kind}`} aria-label={`Example ${item.channel} post: ${post.headline}`}>
      {kind === "web" ? (
        <div className="sgd-post-bar" aria-hidden="true">
          <span className="sgd-post-dots" />
          <span className="sgd-post-url">{item.handle}.example</span>
        </div>
      ) : kind === "email" ? (
        <PostHead item={item} sub={post.headline} plain />
      ) : kind === "chat" ? null : (
        <PostHead item={item} sub={kind === "ad" ? "Sponsored" : item.brand} />
      )}
      {art}
      <p className="sgd-post-cta">
        <span>{post.cta}</span>
        <ArrowRight className="size-4" aria-hidden="true" />
      </p>
    </figure>
  );
}

function PostHead({ item, sub, plain = false }: { item: PlanItem; sub: string; plain?: boolean }) {
  return (
    <div className="sgd-post-head">
      <Image src={item.avatar} alt="" width={64} height={64} className="sgd-post-avatar" />
      <span>
        <b>{plain ? item.brand : item.handle}</b>
        <small>{sub}</small>
      </span>
    </div>
  );
}

/**
 * The words on the picture, set the way a designer would: a giant word printed into the photo
 * (`poster`, blended so the picture shows through), an outlined word over it (`outline`), an
 * italic serif title (`serif`) or a handwritten note (`hand`).
 */
function PostWords({ post }: { post: PlanPost }) {
  return (
    <div className="sgd-post-words">
      {post.word && (post.look === "poster" || post.look === "outline") ? (
        // The word's length sets its size (worked out per post), so it always spans the picture.
        <span className="sgd-post-word" aria-hidden="true" style={{ "--len": post.word.length } as CSSProperties}>
          {post.word}
        </span>
      ) : null}
      {post.look === "serif" ? <span className="sgd-post-kicker">{post.line}</span> : null}
      <p className="sgd-post-headline">{post.headline}</p>
      {post.look === "serif" ? null : <p className="sgd-post-line">{post.line}</p>}
    </div>
  );
}

/**
 * A joined carousel (owner, 2026-12-20: "connect carousels like Loooooo | oooooo | ngggg |
 * Weekend | Alert"): one wide picture runs across all the slides, and a word that is cut at a
 * slide's edge carries on in the next one. Swipe or use the arrows; the strip under it shows all
 * the slides side by side.
 */
function PlanCarousel({ item, picture, post, slides }: { item: PlanItem; picture: PlanPicture; post: PlanPost; slides: readonly string[] }) {
  const [at, setAt] = useState(0);
  const id = useId();
  const go = (n: number) => {
    const next = Math.max(0, Math.min(slides.length - 1, n));
    setAt(next);
    document.getElementById(`${id}-${next}`)?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "start" });
  };
  const slide = (i: number, word: string, big: boolean) => {
    const joinsLeft = /^[a-z]/.test(word);
    const joinsRight = /^[a-z]/.test(slides[i + 1] ?? "");
    const side = joinsLeft && joinsRight ? "fill" : joinsRight ? "end" : joinsLeft ? "start" : "centre";
    return (
      <div
        key={i}
        id={big ? `${id}-${i}` : undefined}
        className="sgd-slide"
        role={big ? "group" : undefined}
        aria-roledescription={big ? "slide" : undefined}
        aria-label={big ? `Slide ${i + 1} of ${slides.length}: ${word}` : undefined}
      >
        <Image src={picture.src} alt="" width={1792} height={768} sizes={big ? "1300px" : "300px"} className="sgd-slide-pano" />
        <span className={`sgd-slide-word sgd-slide-${side}`} aria-hidden="true">
          {word}
        </span>
      </div>
    );
  };
  return (
    <figure className="sgd-post sgd-post-social sgd-carousel" aria-label={`Example ${item.channel} carousel: ${post.headline}. ${picture.alt}.`}>
      <PostHead item={item} sub={item.brand} />
      <div
        className="sgd-carousel-track"
        aria-roledescription="carousel"
        aria-label={`${post.headline}, ${slides.length} slides`}
        onScroll={(e) => {
          const el = e.currentTarget;
          setAt(Math.round(el.scrollLeft / (el.firstElementChild?.clientWidth || 1)));
        }}
      >
        {slides.map((w, i) => slide(i, w, true))}
      </div>
      <div className="sgd-carousel-bar">
        <button type="button" className="sgd-carousel-arrow" aria-label="Previous slide" disabled={at === 0} onClick={() => go(at - 1)}>
          <ArrowLeft className="size-4" aria-hidden="true" />
        </button>
        <span className="sgd-carousel-dots" aria-hidden="true">
          {slides.map((w, i) => (
            <span key={w} data-on={i === at ? "" : undefined} />
          ))}
        </span>
        <button
          type="button"
          className="sgd-carousel-arrow"
          aria-label="Next slide"
          disabled={at === slides.length - 1}
          onClick={() => go(at + 1)}
        >
          <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
      <div className="sgd-carousel-strip" aria-hidden="true">
        {slides.map((w, i) => slide(i, w, false))}
      </div>
      <p className="sgd-carousel-note">All {slides.length} slides side by side: one picture, one sentence.</p>
    </figure>
  );
}

/**
 * A short reel: each scene's picture drifts slowly while its caption pops in, then the next
 * scene takes over, with the progress bar on top as a reel draws it. With motion turned off it
 * shows the first scene, still.
 */
function PlanReel({ item, post, scenes }: { item: PlanItem; post: PlanPost; scenes: { picture: PlanPicture; caption: string }[] }) {
  return (
    <figure className="sgd-post sgd-reel" aria-label={`Example ${item.channel} reel: ${scenes.map((s) => s.caption).join(", ")}`}>
      <div className="sgd-reel-stage">
        {scenes.map((s, i) => (
          <div key={s.picture.src} className="sgd-reel-scene">
            <Image src={s.picture.src} alt={i === 0 ? s.picture.alt : ""} width={560} height={560} sizes="260px" />
            <p className="sgd-reel-caption" aria-hidden="true">
              {s.caption}
            </p>
          </div>
        ))}
        <span className="sgd-reel-progress" aria-hidden="true">
          <span />
        </span>
        <span className="sgd-reel-tag" aria-hidden="true">
          Reel
        </span>
        <span className="sgd-reel-rail" aria-hidden="true">
          <Heart className="size-5" />
          <MessageCircle className="size-5" />
          <Send className="size-5" />
        </span>
        <div className="sgd-reel-foot">
          <Image src={item.avatar} alt="" width={64} height={64} className="sgd-post-avatar" />
          <span>
            <b>{item.handle}</b>
            <small>
              <Music className="size-3" aria-hidden="true" /> Original audio
            </small>
          </span>
        </div>
      </div>
      <p className="sgd-post-cta">
        <span>{post.cta}</span>
        <ArrowRight className="size-4" aria-hidden="true" />
      </p>
    </figure>
  );
}

/* ---------- Create ---------- */

/**
 * A draft that writes itself out a few letters at a time, then shows its checks. It is
 * mounted afresh for each text (the parent keys it). The first one, drawn on the server, is
 * whole from the start, and so is every one when the visitor has turned motion off.
 */
function Draft({ text, format, animate }: { text: string; format: FormatId; animate: boolean }) {
  const [shown, setShown] = useState(() =>
    animate && !window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : text.length,
  );
  const done = shown >= text.length;
  useEffect(() => {
    if (done) return;
    const timer = window.setInterval(() => setShown((n) => n + 3), 16);
    return () => window.clearInterval(timer);
  }, [done]);
  return (
    <>
      <p className={`sgd-draft sgd-draft-${format}`} aria-hidden="true">
        {text.slice(0, shown)}
        {done ? null : <span className="sgd-caret" />}
      </p>
      <ul className="sgd-checks">
        {VOICE_CHECKS.map((c, i) => (
          <li
            key={c}
            className={`sg-badge sgd-check ${done ? "sgd-check-on" : ""}`}
            style={{ transitionDelay: `${i * 140}ms` }}
          >
            <Icon3D name="badge-check" size={20} className="sgd-art" /> {c}
          </li>
        ))}
      </ul>
    </>
  );
}

const VOICE_BEATS: [ToneId, FormatId][] = [
  ["warm", "instagram"],
  ["premium", "email"],
  ["playful", "whatsapp"],
];

function VoiceDemo() {
  const [tone, setTone] = useState<ToneId>("warm");
  const [format, setFormat] = useState<FormatId>("instagram");
  const [touched, setTouched] = useState(false);
  const text = VOICE_SAMPLES[tone][format];
  // Played by itself (EXPLAIN.create): the same brief in three voices, for three channels.
  useBeat((beat) => {
    const [t, f] = VOICE_BEATS[Math.min(beat, VOICE_BEATS.length - 1)]!;
    setTone(t);
    setFormat(f);
    setTouched(true);
  });
  const pick = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setTouched(true);
  };
  return (
    <div className="sgd">
      <div className="sgd-controls">
        <Choice label="Your voice" options={TONES} value={tone} onChange={pick(setTone)} />
        <Choice label="Where it goes" options={FORMATS} value={format} onChange={pick(setFormat)} />
      </div>
      <Window title="Sunrise Holidays · new draft">
        <div className="sgd-voice">
          <p className="sgd-brief">
            <b>You said:</b> {VOICE_BRIEF}
          </p>
          {/* The whole text is in the page for screen readers; the typed copy is for the eye. */}
          <p className="sr-only" aria-live="polite">
            {text}
          </p>
          <Draft key={`${tone}-${format}`} text={text} format={format} animate={touched} />
        </div>
      </Window>
    </div>
  );
}

/* ---------- Languages and markets ---------- */

const LANG_CODE: Record<string, string> = { Marathi: "mr", Tamil: "ta", Hindi: "hi", English: "en" };

/**
 * One approved post, a version for each market: a place (an Indian state or a city, or a
 * country), its language and its currency. Each version is checked before a person may approve
 * it, and a visitor can try the slip the checks catch: a rupee price left in a dirham market.
 */
export function MarketsDemo() {
  const [id, setId] = useState<MarketId>("pune");
  const [slip, setSlip] = useState(false);
  const [approved, setApproved] = useState<MarketId[]>([]);
  const market = MARKETS.find((m) => m.id === id) ?? MARKETS[0]!;
  const text = market.id === "dubai" && slip ? MARKET_SLIP : market.text;
  const checks = checkMarketVersion(market, text);
  const passes = checks.every((c) => c.ok);
  const isApproved = approved.includes(market.id) && passes;
  // Played by itself (EXPLAIN.markets): Pune in Marathi, Chennai in Tamil, then the slip the
  // checks catch in Dubai.
  useBeat((beat) => {
    setApproved([]);
    setId(beat === 0 ? "pune" : beat === 1 ? "chennai" : "dubai");
    setSlip(beat >= 2);
  });
  return (
    <div className="sgd">
      <div className="sgd-controls">
        <Choice
          label="Market"
          options={MARKETS}
          value={id}
          onChange={(v) => {
            setId(v);
            setSlip(false);
          }}
        />
      </div>
      <Window title="Languages and markets">
        <div className="sgd-mk">
          <div className="sgd-mk-market">
            <p className="sgd-mk-kicker">Market</p>
            <p className="sgd-mk-name">{market.label}</p>
            <dl className="sgd-mk-facts">
              <div>
                <dt>Places</dt>
                <dd className="sgd-mk-places">
                  {market.places.map((p) => (
                    <span key={p} className="sg-badge">
                      {p}
                    </span>
                  ))}
                </dd>
              </div>
              <div>
                <dt>Language</dt>
                <dd>{market.language}</dd>
              </div>
              <div>
                <dt>Currency</dt>
                <dd>{market.currency.code}</dd>
              </div>
            </dl>
            <p className="sgd-mk-ad">
              <ChannelIcon name="Ads" size={24} />
              <span>
                <b>Ads reach</b> {market.places.join(", ")}. Picked by name.
              </span>
            </p>
          </div>
          <div className="sgd-mk-version" aria-live="polite">
            <p className="sgd-mk-kicker">
              {market.language} version for {market.label}
            </p>
            <p className="sgd-mk-text" lang={LANG_CODE[market.language]}>
              {text}
            </p>
            <p className="sgd-mk-original">
              <b>Approved original:</b> {MARKET_ORIGINAL}
            </p>
            <ul className="sgd-mk-checks">
              {checks.map((c) => (
                <li key={c.id} data-ok={c.ok ? "" : undefined}>
                  <span className="sgd-mk-mark" aria-hidden="true">
                    {c.ok ? <Check className="size-3.5" /> : "!"}
                  </span>
                  <span>
                    <b>{c.label}</b>
                    <small>{c.detail}</small>
                  </span>
                  <span className="sr-only">{c.ok ? "passed" : "failed"}</span>
                </li>
              ))}
            </ul>
            <div className="sgd-mk-actions">
              {isApproved ? (
                <p className="sgd-mk-done">
                  <Check className="size-4" aria-hidden="true" /> Approved by you. Ready to go out in {market.label}.
                </p>
              ) : (
                <Button type="button" size="sm" disabled={!passes} onClick={() => setApproved((a) => [...a, market.id])}>
                  Approve
                </Button>
              )}
              {market.id === "dubai" ? (
                <Button type="button" size="sm" variant="secondary" aria-pressed={slip} onClick={() => setSlip((v) => !v)}>
                  {slip ? "Put the AED price back" : "Try a mistake: leave the rupee price"}
                </Button>
              ) : null}
            </div>
            {passes ? null : <p className="sgd-mk-why">A version can be approved only when every check passes.</p>}
          </div>
        </div>
      </Window>
    </div>
  );
}

/* ---------- Publish ---------- */

function PublishDemo() {
  const last = PUBLISH_STAGES.length - 1 + PUBLISH_CHANNELS.length - 1;
  const [tick, setTick] = useState(0);
  const [started, setStarted] = useState(false);
  const running = started && tick < last;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setTick((t) => Math.min(last, t + 1)), 650);
    return () => window.clearInterval(timer);
  }, [running, last]);
  const finished = tick >= last;
  // Played by itself (EXPLAIN.publish): it goes out, then each channel says it is live.
  useBeat((beat) => {
    if (beat === 0) {
      setTick(0);
      setStarted(true);
    }
  });
  return (
    <div className="sgd">
      <Window title="One post. Every channel.">
        <div className="sgd-publish">
          <ul className="sgd-publish-list" aria-live="polite">
            {PUBLISH_CHANNELS.map((c, i) => {
              const stage = publishStage(tick, i);
              return (
                <li key={c} className={`sgd-publish-row sgd-stage-${stage}`}>
                  <span className="sgd-publish-name">
                    <ChannelIcon name={c} />
                    {c}
                  </span>
                  <span className="sgd-track" aria-hidden="true">
                    <span style={{ width: `${(stage / (PUBLISH_STAGES.length - 1)) * 100}%` }} />
                  </span>
                  <span className="sgd-publish-state">
                    {stage === PUBLISH_STAGES.length - 1 ? (
                      <Check className="size-3.5" strokeWidth={3} aria-hidden="true" />
                    ) : null}
                    {PUBLISH_STAGES[stage]}
                  </span>
                </li>
              );
            })}
          </ul>
          <div className="sgd-actions">
            {finished ? (
              <button
                type="button"
                className="sg-btn sg-btn-ghost sgd-btn"
                onClick={() => {
                  setTick(0);
                  setStarted(false);
                }}
              >
                <RotateCcw className="size-4" aria-hidden="true" /> Run it again
              </button>
            ) : (
              <button
                type="button"
                className="sg-btn sg-btn-primary sgd-btn"
                disabled={running}
                onClick={() => setStarted(true)}
              >
                <Play className="size-4" aria-hidden="true" /> {running ? "Going out…" : "Send it out"}
              </button>
            )}
            <p className="sgd-hint">
              {finished
                ? "Live only counts once the platform says so."
                : "In the app this happens on schedule, at the time you approved."}
            </p>
          </div>
        </div>
      </Window>
    </div>
  );
}

/* ---------- Advertise ---------- */

const EXTRA = 5_000;

function BudgetDemo() {
  const id = useId();
  const [limit, setLimit] = useState(50_000);
  const [day, setDay] = useState(0);
  const [started, setStarted] = useState(false);
  const [refused, setRefused] = useState(0);
  const running = started && day < BUDGET_DAYS;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setDay((d) => Math.min(BUDGET_DAYS, d + 1)), 110);
    return () => window.clearInterval(timer);
  }, [running]);
  const { spent, held } = exampleSpend(limit, day);
  const over = !mayIncrease(limit, spent, EXTRA);
  const reset = (value: number) => {
    setLimit(value);
    setDay(0);
    setStarted(false);
    setRefused(0);
  };
  // Played by itself (EXPLAIN.ads): the month runs up to the limit, stops, and a request for
  // more is refused.
  useBeat((beat) => {
    if (beat === 0) {
      setLimit(50_000);
      setRefused(0);
      setDay(0);
      setStarted(true);
    } else if (beat === 2) {
      setDay(BUDGET_DAYS);
      setRefused(1);
    }
  });
  return (
    <div className="sgd">
      <div className="sgd-controls">
        <div className="sgd-choice sgd-range">
          <label htmlFor={id} className="sgd-choice-label">
            Your monthly limit: <b>{rupees(limit)}</b>
          </label>
          <input
            id={id}
            type="range"
            min={BUDGET_MIN}
            max={BUDGET_MAX}
            step={BUDGET_STEP}
            value={limit}
            className="mos-range"
            style={{ "--at": (limit - BUDGET_MIN) / (BUDGET_MAX - BUDGET_MIN) } as React.CSSProperties}
            onChange={(e) => reset(Number(e.target.value))}
          />
        </div>
      </div>
      <Window title="Ad spend this month">
        <div className="sgd-budget">
          <p className="sgd-budget-sum" aria-live="polite">
            <b>{rupees(spent)}</b> of {rupees(limit)} · day {day} of {BUDGET_DAYS}
          </p>
          <div className={`sgd-meter ${held ? "sgd-meter-held" : ""}`} aria-hidden="true">
            <span style={{ width: `${(spent / limit) * 100}%` }} />
          </div>
          <ul className="sgd-log" aria-live="polite">
            {held ? (
              <li className="sgd-log-good">
                <Check className="size-3.5" strokeWidth={3} aria-hidden="true" /> Limit reached. Ads paused. Not one
                rupee over.
              </li>
            ) : null}
            {refused > 0 ? (
              <li key={refused} className="sgd-log-stop">
                Refused: {rupees(EXTRA)} more would pass your limit.
              </li>
            ) : null}
            {day === 0 ? <li className="sgd-log-idle">Set a limit, then run the month.</li> : null}
          </ul>
          <div className="sgd-actions sgd-actions-row">
            <button
              type="button"
              className="sg-btn sg-btn-primary sgd-btn"
              disabled={running}
              onClick={() => {
                if (day >= BUDGET_DAYS) setDay(0);
                setRefused(0);
                setStarted(true);
              }}
            >
              <Play className="size-4" aria-hidden="true" /> {day >= BUDGET_DAYS ? "Run it again" : "Run the month"}
            </button>
            <button
              type="button"
              className="sg-btn sg-btn-ghost sgd-btn"
              disabled={running || !over}
              onClick={() => setRefused((n) => n + 1)}
            >
              Try to spend {rupees(EXTRA)} more
            </button>
          </div>
        </div>
      </Window>
    </div>
  );
}

/* ---------- Measure ---------- */

function ProofIcon({ id }: { id: string }) {
  const name = PROOF_ICON[id];
  return name ? <Icon3D name={name} size={32} className="sgd-art" /> : null;
}

function ProofDemo() {
  const [open, setOpen] = useState(PROOFS[0]!.id);
  const proof = PROOFS.find((p) => p.id === open) ?? PROOFS[0]!;
  // Played by itself (EXPLAIN.results): each number's receipt in turn.
  useBeat((beat) => setOpen(PROOFS[Math.min(beat, PROOFS.length - 1)]!.id));
  return (
    <div className="sgd">
      <Window title="Results · last 28 days">
        <div className="sgd-proof">
          <div className="sgd-proof-tiles">
            {PROOFS.map((p) => (
              <button
                key={p.id}
                type="button"
                className={`sgd-proof-tile ${p.kind === "Not available" ? "sgd-proof-missing" : ""}`}
                aria-pressed={p.id === open}
                onClick={() => setOpen(p.id)}
              >
                <span className="sgd-proof-label">
                  <ProofIcon id={p.id} />
                  {p.label}
                </span>
                <span className="sgd-proof-value">{p.value}</span>
                <span className="sgd-proof-kind">{p.kind}</span>
              </button>
            ))}
          </div>
          <dl className="sgd-receipt" aria-live="polite">
            <div>
              <dt>Where it came from</dt>
              <dd>{proof.source}</dd>
            </div>
            <div>
              <dt>How it was worked out</dt>
              <dd>{proof.how}</dd>
            </div>
          </dl>
          <p className="sgd-hint">Tap a number to see its receipt.</p>
        </div>
      </Window>
    </div>
  );
}

/* ---------- Control ---------- */

export function ControlDemo() {
  const [modes, setModes] = useState<Record<string, ModeId>>(() =>
    Object.fromEntries(CONTROL_ROWS.map((r) => [r.id, r.start])),
  );
  const [paused, setPaused] = useState(false);
  // Played by itself (EXPLAIN.control): publishing goes from Suggest to Ask first to Act alone,
  // then one tap pauses everything, then it comes back on.
  useBeat((beat) => {
    const start = Object.fromEntries(CONTROL_ROWS.map((r) => [r.id, r.start])) as Record<string, ModeId>;
    const posts: ModeId = beat === 0 ? "suggest" : beat === 1 ? "ask" : "alone";
    setModes({ ...start, posts });
    setPaused(beat === 3);
  });
  return (
    <div className="sg-stage sg-stage-control sgd-stage">
      <div className="sgd">
        <div className="sg-window sgd-window">
          <div className="sg-window-bar">
            <span>AI controls</span>
            <span className={`sg-tag ${paused ? "sgd-tag-paused" : "sg-tag-live"}`}>
              {paused ? "Paused" : "Autopilot on"}
            </span>
          </div>
          <div className={`sgd-control ${paused ? "sgd-control-paused" : ""}`}>
            {CONTROL_ROWS.map((r) => {
              const mode = modes[r.id] ?? r.start;
              return (
                <div key={r.id} className="sgd-control-row">
                  <div className="sgd-control-head">
                    <span className="sgd-control-name">{r.label}</span>
                    {r.locked ? (
                      <span className="sgd-locked">
                        <Icon3D name="users" size={20} className="sgd-art" />
                        {r.locked}
                      </span>
                    ) : (
                      <div role="group" aria-label={r.label} className="mos-segmented mos-segmented-even">
                        {MODES.map((m) => (
                          <button
                            key={m.id}
                            type="button"
                            aria-pressed={m.id === mode}
                                            disabled={paused}
                            onClick={() => setModes((all) => ({ ...all, [r.id]: m.id }))}
                          >
                            <OptionIcon id={m.id} size={20} />
                            {m.label}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                  <p className="sgd-control-then" aria-live="polite">
                    {paused ? PAUSED_LINE : r.then[mode]}
                  </p>
                </div>
              );
            })}
            <button
              type="button"
              className={`sgd-pause ${paused ? "sgd-pause-on" : ""}`}
              aria-pressed={paused}
              onClick={() => setPaused((p) => !p)}
            >
              {paused ? <Play className="size-4" aria-hidden="true" /> : <CirclePause className="size-4" aria-hidden="true" />}
              {paused ? "Switch everything back on" : "Pause everything"}
            </button>
          </div>
        </div>
        <p className="sgd-hint sgd-hint-light">An example. Your real switches are in the app.</p>
      </div>
    </div>
  );
}

/* ---------- Set it up, once ---------- */

function reduced(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The setup wizard in four short parts, drawn with the app's own setup parts (@mos/ui setup kit). */
export function SetupDemo() {
  const [stage, setStage] = useState(0);
  const [read, setRead] = useState(-1);
  const [connected, setConnected] = useState<string[]>([]);
  const reading = read >= 0 && read < SETUP_READING.length;
  useEffect(() => {
    if (!reading) return;
    const timer = window.setTimeout(
      () => {
        if (read + 1 >= SETUP_READING.length) {
          setRead(SETUP_READING.length);
          setStage(1);
        } else setRead(read + 1);
      },
      reduced() ? 0 : 750,
    );
    return () => window.clearTimeout(timer);
  }, [read, reading]);
  const done = connected.length === SETUP_ACCOUNTS.length;
  const restart = () => {
    setStage(0);
    setRead(-1);
    setConnected([]);
  };
  // Played by itself (EXPLAIN.setup): the two addresses, the reading and its answers, the
  // suggested goals, then the accounts connecting one by one.
  useBeat((beat) => {
    if (beat === 0) return restart();
    if (beat === 1) {
      setConnected([]);
      setStage(0);
      setRead(0);
      return;
    }
    if (beat === 2) {
      setRead(SETUP_READING.length);
      setStage(2);
      return;
    }
    setRead(SETUP_READING.length);
    setStage(3);
    setConnected([]);
    const timers = SETUP_ACCOUNTS.map((a, i) =>
      window.setTimeout(() => setConnected((all) => (all.includes(a) ? all : [...all, a])), 700 * (i + 1)),
    );
    return () => timers.forEach((t) => window.clearTimeout(t));
  });
  const steps = SETUP_STAGES.map((label, i) => ({
    key: label,
    label,
    href: "#step-setup",
    state: i < stage || (i === 3 && done) ? ("done" as const) : ("todo" as const),
    current: i === stage,
    art: <Icon3D name={SETUP_ART[i]!} size={20} />,
  }));
  return (
    <div className="sgd sgd-setup">
      <p className="sgd-setup-head">
        <span>Set up your business</span>
        <span className="sgd-setup-tag">Example</span>
      </p>
      <div className="sgd-setup-grid">
        <StepRail title="Setup steps" note="About 3 minutes" steps={steps} />
        <div aria-live="polite">
          {stage === 0 && !reading ? (
            <QuestionCard
              title="Where can we find you online?"
              hint="Give us your website and Instagram page. Your AI team reads them and fills in every next step. You just check and edit."
              art={<Icon3D name="sparkles" size={64} />}
              headingLevel={3}
            >
              <label className="mos-hero-input flex items-center gap-3">
                <Globe className="size-5 text-fg-muted" aria-hidden="true" />
                <span className="sr-only">Your website</span>
                <input readOnly value="sunriseholidays.example" />
              </label>
              <label className="mos-hero-input flex items-center gap-3">
                <ChannelLogo channel="instagram" size={20} className="shrink-0" />
                <span className="sr-only">Your Instagram page</span>
                <input readOnly value="sunriseholidays" />
              </label>
              <StepBar>
                <Button type="button" onClick={() => setRead(0)}>
                  Read and fill in for me
                </Button>
              </StepBar>
            </QuestionCard>
          ) : null}
          {stage === 0 && reading ? (
            <QuestionCard title="Reading your website" hint="This takes about a minute in the app." headingLevel={3}>
              <div className="sgd-setup-scan">
                <ScanChecklist
                  label="Reading your website"
                  items={SETUP_READING.map((line, i) => ({
                    label: line,
                    state: i < read ? ("done" as const) : i === read ? ("working" as const) : ("waiting" as const),
                  }))}
                />
                <Orbit
                  busy
                  centre={<Icon3D name="globe" size={96} />}
                  items={SETUP_ORBIT.map((n) => (
                    <Icon3D key={n} name={n} size={40} />
                  ))}
                />
              </div>
            </QuestionCard>
          ) : null}
          {stage === 1 ? (
            <QuestionCard
              title="Is this you?"
              hint="We filled these in from your website. Change anything that's off."
              art={<Icon3D name="building" size={64} />}
              badge={<AiBadge />}
              headingLevel={3}
            >
              <div className="sgd-setup-answers">
                {SETUP_ANSWERS.map((a) => (
                  <Field key={a.id} id={`sgd-${a.id}`} label={a.label}>
                    <Input id={`sgd-${a.id}`} defaultValue={a.value} />
                  </Field>
                ))}
              </div>
              <StepBar>
                <HintBubble>Just fix what&apos;s off.</HintBubble>
                <Button type="button" onClick={() => setStage(2)}>
                  Looks right
                </Button>
              </StepBar>
            </QuestionCard>
          ) : null}
          {stage === 2 ? (
            <QuestionCard
              title="What would make this a great year?"
              hint="We picked a few from what your website shows. Change them freely."
              art={<Icon3D name="target" size={64} />}
              badge={<AiBadge>Suggested for you</AiBadge>}
              headingLevel={3}
            >
              <PictureChoice
                name="sgd_goals"
                legend="Your goals"
                hideLegend
                multiple
                round
                defaultValue={SETUP_GOALS.filter((g) => g.suggested).map((g) => g.id)}
                options={SETUP_GOALS.map((g) => ({ value: g.id, label: g.label, icon: <Icon3D name={g.icon} size={56} /> }))}
              />
              <StepBar>
                <HintBubble>Pick two or three. Dream big.</HintBubble>
                <Button type="button" onClick={() => setStage(3)}>
                  Save and continue
                </Button>
              </StepBar>
            </QuestionCard>
          ) : null}
          {stage === 3 ? (
            <QuestionCard
              title={done ? "All set. Your AI team gets to work." : "Connect your accounts"}
              hint={done ? "Your first month's plan is next." : "You sign in on each platform's own page. We never see a password."}
              art={<Icon3D name={done ? "rocket" : "plug"} size={64} />}
              headingLevel={3}
            >
              <ul className="sgd-setup-accounts">
                {SETUP_ACCOUNTS.map((a) => {
                  const on = connected.includes(a);
                  return (
                    <li key={a}>
                      <span className="sgd-publish-name">
                        <ChannelIcon name={a} size={34} />
                        {a}
                      </span>
                      {on ? (
                        <span className="sgd-setup-ok">
                          <Check className="size-3.5" strokeWidth={3} aria-hidden="true" /> Connected
                        </span>
                      ) : (
                        <Button type="button" variant="secondary" size="sm" onClick={() => setConnected((all) => [...all, a])}>
                          Connect
                          <span className="sr-only"> {a}</span>
                        </Button>
                      )}
                    </li>
                  );
                })}
              </ul>
              {done ? (
                <StepBar>
                  <Button type="button" variant="secondary" onClick={restart}>
                    <RotateCcw className="size-4" aria-hidden="true" /> Start again
                  </Button>
                </StepBar>
              ) : null}
            </QuestionCard>
          ) : null}
        </div>
      </div>
    </div>
  );
}

const SETUP_ART = ["sparkles", "building", "target", "plug"] as const;
const SETUP_ORBIT = ["palette", "images", "package", "users", "target", "star"] as const;

/* ---------- Your daily check-in ---------- */

/** Home with one post waiting: read it, approve it, then drag it to another day if you like. */
export function DailyDemo() {
  const [approved, setApproved] = useState(false);
  const [day, setDay] = useState<number>(DAILY_POST.day);
  const [moved, setMoved] = useState(false);
  const [over, setOver] = useState<number | null>(null);
  const move = (to: number) => {
    const next = Math.max(0, Math.min(DAILY_DAYS.length - 1, to));
    setDay(next);
    setMoved(next !== DAILY_POST.day);
  };
  // Played by itself (EXPLAIN.daily): the post waiting, approved, then moved two days on.
  useBeat((beat) => {
    setApproved(beat >= 1);
    if (beat >= 2) move(DAILY_POST.day + 2);
    else move(DAILY_POST.day);
  });
  return (
    <div className="sgd">
      <Window title="Home">
        <div className="sgd-daily">
          <p className="sgd-daily-head" aria-live="polite">
            <Icon3D name={approved ? "badge-check" : "bell"} size={30} className="sgd-art" />
            {approved ? "All clear. Nothing is waiting for you." : "Good morning. One post is waiting for you."}
          </p>
          {approved ? null : (
            <article className="sgd-daily-post">
              <p className="sgd-plan-when">
                <ChannelIcon name={DAILY_POST.channel} />
                {DAILY_POST.channel} · {DAILY_DAY_NAMES[DAILY_POST.day]} at {DAILY_POST.time}
              </p>
              <p className="sgd-daily-title">{DAILY_POST.title}</p>
              <p className="sgd-daily-text">{DAILY_POST.text}</p>
              <ul className="sgd-checks">
                {VOICE_CHECKS.map((c) => (
                  <li key={c} className="sg-badge sgd-check sgd-check-on">
                    <Icon3D name="badge-check" size={20} className="sgd-art" /> {c}
                  </li>
                ))}
              </ul>
              <div className="sgd-actions">
                <button type="button" className="sg-btn sg-btn-primary sgd-btn" onClick={() => setApproved(true)}>
                  <Check className="size-4" strokeWidth={3} aria-hidden="true" /> Approve
                </button>
              </div>
            </article>
          )}
          {approved ? (
            <div className="sgd-daily-week">
              <p className="sgd-choice-label">This week · drag the post to another day</p>
              <ol className="sgd-week" aria-label="This week">
                {DAILY_DAYS.map((d, i) => (
                  <li
                    key={d}
                    className={`sgd-week-day ${over === i ? "sgd-week-over" : ""}`}
                    onDragOver={(e) => {
                      e.preventDefault();
                      setOver(i);
                    }}
                    onDragLeave={() => setOver((o) => (o === i ? null : o))}
                    onDrop={(e) => {
                      e.preventDefault();
                      setOver(null);
                      move(i);
                    }}
                  >
                    <span className="sgd-week-name">{d}</span>
                    {i === day ? (
                      <span
                        className="sgd-week-post"
                        draggable
                        onDragStart={(e) => e.dataTransfer.setData("text/plain", "post")}
                        onDragEnd={() => setOver(null)}
                      >
                        <ChannelIcon name={DAILY_POST.channel} size={22} />
                        {DAILY_POST.time}
                      </span>
                    ) : (
                      <button
                        type="button"
                        className="sgd-week-drop"
                        aria-label={`Move the post to ${DAILY_DAY_NAMES[i]}`}
                        onClick={() => move(i)}
                      />
                    )}
                  </li>
                ))}
              </ol>
              <div className="sgd-actions sgd-actions-row">
                <button
                  type="button"
                  className="sg-btn sg-btn-ghost sgd-btn sgd-btn-small"
                  disabled={day === 0}
                  onClick={() => move(day - 1)}
                >
                  <ArrowLeft className="size-4" aria-hidden="true" /> A day earlier
                </button>
                <button
                  type="button"
                  className="sg-btn sg-btn-ghost sgd-btn sgd-btn-small"
                  disabled={day === DAILY_DAYS.length - 1}
                  onClick={() => move(day + 1)}
                >
                  A day later <ArrowRight className="size-4" aria-hidden="true" />
                </button>
              </div>
              <p className="sgd-hint sgd-daily-note" aria-live="polite">
                {moved
                  ? `Moved to ${DAILY_DAY_NAMES[day]}. It keeps its time: ${DAILY_POST.time}.`
                  : `Approved. It goes out ${DAILY_DAY_NAMES[day]} at ${DAILY_POST.time}.`}
              </p>
              <div className="sgd-actions">
                <button
                  type="button"
                  className="sg-btn sg-btn-ghost sgd-btn sgd-btn-small"
                  onClick={() => {
                    setApproved(false);
                    setDay(DAILY_POST.day);
                    setMoved(false);
                  }}
                >
                  <RotateCcw className="size-4" aria-hidden="true" /> Start again
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </Window>
    </div>
  );
}

/** The example in its own soft stage, as the feature examples are. */
export function StoryDemo({ which }: { which: "setup" | "daily" }) {
  return <div className="sg-stage sg-stage-plan sgd-stage">{which === "setup" ? <SetupDemo /> : <DailyDemo />}</div>;
}

const DEMOS: Record<Art, () => React.JSX.Element> = {
  plan: PlanDemo,
  create: VoiceDemo,
  publish: PublishDemo,
  ads: BudgetDemo,
  results: ProofDemo,
};

/** The interactive example for one feature chapter, on that chapter's coloured stage. */
export function FeatureDemo({ art }: { art: Art }) {
  const Demo = DEMOS[art];
  return (
    <div className={`sg-stage sg-stage-${art} sgd-stage`}>
      <Demo />
    </div>
  );
}
