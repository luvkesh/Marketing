"use client";

import { ChevronLeft, ChevronRight, Pause, Play, Volume2, X } from "lucide-react";
import { createPortal } from "react-dom";
import { useCallback, useEffect, useRef, useState } from "react";

import { announceSound, onOtherSound } from "@/lib/landing-sound";
import { TOUR } from "@/lib/site";

function show(target: string): void {
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.getElementById(target)?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "center" });
}

/**
 * The landing page's audio tour (lib/site.ts TOUR). Nothing loads or plays until the visitor
 * presses "Listen to the tour"; then each step scrolls its part of the page into view and plays
 * its recording (public/landing/tour/, one warm recorded voice for everyone instead of the
 * browser's own voices). The words are also shown in the player, which is the whole tour when
 * a recording cannot play. The player is placed at the page's root, because the hero section
 * it is opened from is its own stacking layer and later sections would cover it.
 */
export function LandingTour() {
  const [index, setIndex] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [failed, setFailed] = useState(false);
  const [host, setHost] = useState<Element | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  // One element for the whole tour: a browser lets it play once the visitor has pressed play on it.
  const audio = useRef<HTMLAudioElement | null>(null);
  // The part whose recording the element holds now, so a step is never started twice.
  const loaded = useRef<number | null>(null);

  const player = useCallback((): HTMLAudioElement => {
    if (audio.current) return audio.current;
    const el = new Audio();
    el.preload = "auto";
    el.addEventListener("ended", () => {
      setIndex((i) => (i === null || i + 1 >= TOUR.length ? null : i + 1));
    });
    el.addEventListener("error", () => setFailed(true));
    audio.current = el;
    return el;
  }, []);

  const start = useCallback(
    (i: number) => {
      const step = TOUR[i];
      if (!step) return;
      const el = player();
      loaded.current = i;
      el.src = step.audio;
      // The product video's commentary goes quiet while the tour talks.
      announceSound("tour");
      el.play().then(
        () => setFailed(false),
        (e: unknown) => {
          // A newer part replacing this one is not a failure.
          if (!(e instanceof DOMException && e.name === "AbortError")) setFailed(true);
        },
      );
    },
    [player],
  );

  const stop = useCallback(() => {
    loaded.current = null;
    const el = audio.current;
    if (!el) return;
    el.pause();
    el.removeAttribute("src");
    el.load();
  }, []);

  const close = useCallback(() => {
    stop();
    setIndex(null);
    setPaused(false);
    setFailed(false);
    opener.current?.focus();
  }, [stop]);

  const step = index === null ? undefined : TOUR[index];

  useEffect(() => {
    if (index === null || !step) return;
    show(step.target);
    if (loaded.current !== index) start(index);
  }, [index, step, start]);

  // And the tour waits, paused, when the visitor turns the video's sound on.
  useEffect(
    () =>
      onOtherSound("tour", () => {
        audio.current?.pause();
        setPaused(true);
      }),
    [],
  );

  useEffect(() => {
    if (index === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    const onHide = () => {
      audio.current?.pause();
      setPaused(true);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pagehide", onHide);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pagehide", onHide);
    };
  }, [index, close]);

  useEffect(() => stop, [stop]);

  const go = (to: number) => {
    const i = Math.min(Math.max(to, 0), TOUR.length - 1);
    setPaused(false);
    // Started here, inside the press, because some browsers only let sound start from one.
    start(i);
    setIndex(i);
  };

  const togglePause = () => {
    const el = audio.current;
    if (!el) return;
    if (paused) {
      setPaused(false);
      announceSound("tour");
      el.play().catch(() => setFailed(true));
    } else {
      setPaused(true);
      el.pause();
    }
  };

  return (
    <>
      <button
        ref={opener}
        type="button"
        className="sg-btn sg-btn-ghost h-12 px-7 text-[15px]"
        aria-expanded={index !== null}
        onClick={(e) => {
          setHost(e.currentTarget.closest(".sg") ?? document.body);
          if (index === null) go(0);
          else close();
        }}
      >
        <Volume2 className="size-4" aria-hidden="true" />
        Listen to the tour
      </button>

      {index !== null && step && host ? createPortal(
        <section aria-label="Audio tour" className="sg-tour">
          <div className="sg-tour-bar" aria-hidden="true">
            <span style={{ width: `${((index + 1) / TOUR.length) * 100}%` }} />
          </div>
          <div className="flex items-start gap-3">
            <div className="min-w-0 flex-1 text-left">
              <p className="sg-eyebrow">
                {step.label} · {index + 1} of {TOUR.length}
              </p>
              <p className="mt-1.5 text-[15px] leading-relaxed">{step.say}</p>
              {failed ? (
                <p className="sg-dim mt-1.5 text-xs">The sound could not play here, so the tour is shown as text.</p>
              ) : null}
            </div>
            <button type="button" className="sg-tour-btn" aria-label="Close the tour" onClick={close}>
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>
          <div className="mt-3 flex items-center justify-center gap-2">
            <button
              type="button"
              className="sg-tour-btn"
              aria-label="Previous part"
              disabled={index === 0}
              onClick={() => go(index - 1)}
            >
              <ChevronLeft className="size-5" aria-hidden="true" />
            </button>
            {failed ? null : (
              <button
                type="button"
                className="sg-tour-btn sg-tour-btn-main"
                aria-label={paused ? "Resume the tour" : "Pause the tour"}
                onClick={togglePause}
              >
                {paused ? <Play className="size-5" aria-hidden="true" /> : <Pause className="size-5" aria-hidden="true" />}
              </button>
            )}
            <button
              type="button"
              className="sg-tour-btn"
              aria-label="Next part"
              disabled={index === TOUR.length - 1}
              onClick={() => go(index + 1)}
            >
              <ChevronRight className="size-5" aria-hidden="true" />
            </button>
          </div>
        </section>,
        host,
      ) : null}
    </>
  );
}
