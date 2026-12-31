"use client";

import { Pause, Play, Volume2, VolumeX, X } from "lucide-react";
import { createPortal } from "react-dom";
import { useCallback, useEffect, useRef, useState } from "react";

import { announceSound, onOtherSound } from "@/lib/landing-sound";
import { TOUR } from "@/lib/site";

/**
 * The part of the page the visitor is reading: the last tour part whose heading has come up
 * past 60% of the window's height. The parts are in page order, so this follows the scroll.
 */
function sectionInView(): number {
  const line = window.innerHeight * 0.6;
  let at = 0;
  TOUR.forEach((step, i) => {
    const el = document.getElementById(step.target);
    // A part hidden at this screen size (phones skip some) has no box and is passed over.
    if (el && el.getClientRects().length > 0 && el.getBoundingClientRect().top <= line) at = i;
  });
  return at;
}

/** The line under the part's name: what the tour is doing now. */
export function tourStatus(s: { paused: boolean; finished: boolean; failed: boolean; last: boolean }): string {
  if (s.paused) return "Paused";
  if (s.failed) return s.last ? "Read the words. That's the tour." : "Read the words, then scroll on";
  if (s.finished) return s.last ? "That's the tour. Thanks for listening!" : "Scroll on for the next part";
  return "Playing";
}

/**
 * The landing page's audio tour (lib/site.ts TOUR). Nothing loads or plays until the visitor
 * presses "Listen to the tour". After that the page never moves by itself: each part's
 * recording (public/landing/tour/) plays when the visitor scrolls to its part of the page, and
 * the tour waits there until they scroll on. The small player sits at the bottom right with
 * play/pause, mute, captions (off until CC is pressed) and close. When a recording cannot play,
 * the captions come on so the words are still there. The player is placed at the page's root,
 * because the hero section it is opened from is its own stacking layer.
 */
export function LandingTour() {
  const [open, setOpen] = useState(false);
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);
  const [muted, setMuted] = useState(false);
  const [captions, setCaptions] = useState(false);
  const [finished, setFinished] = useState(false);
  const [failed, setFailed] = useState(false);
  const [host, setHost] = useState<Element | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLElement | null>(null);
  // The player's height, so the page gets as much room at its end and the player never covers
  // the footer.
  const [room, setRoom] = useState(0);
  // One element for the whole tour: a browser lets it play once the visitor has pressed play on it.
  const audio = useRef<HTMLAudioElement | null>(null);
  // The part whose recording the element holds now, so a part is never started twice in a row.
  const loaded = useRef<number | null>(null);

  const player = useCallback((): HTMLAudioElement => {
    if (audio.current) return audio.current;
    const el = new Audio();
    el.preload = "auto";
    el.addEventListener("ended", () => setFinished(true));
    el.addEventListener("error", () => {
      if (el.getAttribute("src")) setFailed(true);
    });
    audio.current = el;
    return el;
  }, []);

  const start = useCallback(
    (i: number) => {
      const step = TOUR[i];
      if (!step) return;
      const el = player();
      loaded.current = i;
      setFinished(false);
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
    // Focus goes back to the opener only when it was in the player (which is going away), and
    // without scrolling: the visitor stays where they were reading.
    const inside = Boolean(panel.current?.contains(document.activeElement));
    stop();
    setOpen(false);
    setPaused(false);
    setFinished(false);
    setFailed(false);
    if (inside) opener.current?.focus({ preventScroll: true });
  }, [stop]);

  // Follow the visitor's scrolling: a new part of the page plays its part of the tour.
  useEffect(() => {
    if (!open) return;
    let frame = 0;
    const onScroll = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setIndex(sectionInView()));
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, [open]);

  useEffect(() => {
    if (open && !paused && loaded.current !== index) start(index);
  }, [open, paused, index, start]);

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
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      // An Escape that a dialog (the sign-in pop-up) has already used closes only that dialog.
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (e.target instanceof Element && e.target.closest("[role=dialog],[role=alertdialog]")) return;
      close();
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
  }, [open, close]);

  useEffect(() => stop, [stop]);

  useEffect(() => {
    const el = panel.current;
    if (!open || !el || typeof ResizeObserver === "undefined") return;
    const measure = () => setRoom(el.offsetHeight);
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, [open, host]);

  const begin = (from: Element) => {
    setHost(from.closest(".sg") ?? document.body);
    const i = sectionInView();
    setIndex(i);
    setPaused(false);
    setOpen(true);
    // Started here, inside the press, because some browsers only let sound start from one.
    start(i);
  };

  const togglePause = () => {
    if (paused) {
      setPaused(false);
      // Scrolled to another part while paused: that part starts; otherwise carry on.
      if (loaded.current === index && !finished) {
        announceSound("tour");
        audio.current?.play().catch(() => setFailed(true));
      } else start(index);
    } else {
      setPaused(true);
      audio.current?.pause();
    }
  };

  // When the sound failed, the main button tries it again instead of pausing a silent tour.
  const retry = () => {
    setPaused(false);
    start(index);
  };

  const toggleMute = () => {
    setMuted((m) => {
      const next = !m;
      player().muted = next;
      return next;
    });
  };

  const step = TOUR[index];
  const showWords = captions || failed;
  const last = index === TOUR.length - 1;

  return (
    <>
      <button
        ref={opener}
        type="button"
        className="sg-btn sg-btn-ghost h-12 px-7 text-[0.9375rem]"
        aria-expanded={open}
        onClick={(e) => {
          if (open) close();
          else begin(e.currentTarget);
        }}
      >
        <Volume2 className="size-4" aria-hidden="true" />
        Listen to the tour
      </button>

      {open && step && host ? createPortal(
        <>
        {/* Room at the page's end as tall as the player, so the footer can scroll out from under it. */}
        <div aria-hidden="true" data-tour-room="" style={{ height: room ? `calc(${room}px + 2rem)` : undefined }} />
        <section ref={panel} aria-label="Audio tour" className="sg-tour">
          <div className="sg-tour-bar" aria-hidden="true">
            <span style={{ width: `${((index + 1) / TOUR.length) * 100}%` }} />
          </div>
          {showWords ? (
            <p className="sg-tour-words [@media(max-height:420px)]:max-h-[4.65em] [@media(max-height:420px)]:overflow-y-auto" aria-live="polite">
              {step.say}
            </p>
          ) : null}
          {failed ? <p className="sg-dim mb-2 text-xs">The sound could not play here, so the words are shown.</p> : null}
          <div className="flex items-center gap-1">
            <div className="min-w-0 flex-1 text-left">
              <p className="sg-eyebrow block truncate">
                {step.label} · {index + 1} of {TOUR.length}
              </p>
              <p className="sg-dim truncate text-xs" aria-live="polite">
                {tourStatus({ paused, finished, failed, last })}
              </p>
            </div>
            {failed && !paused ? (
              <button type="button" className="sg-tour-btn sg-tour-btn-main" aria-label="Try the sound again" onClick={retry}>
                <Play className="size-4" aria-hidden="true" />
              </button>
            ) : (
              <button
                type="button"
                className="sg-tour-btn sg-tour-btn-main"
                aria-label={paused ? "Resume the tour" : "Pause the tour"}
                onClick={togglePause}
              >
                {paused ? <Play className="size-4" aria-hidden="true" /> : <Pause className="size-4" aria-hidden="true" />}
              </button>
            )}
            <button
              type="button"
              className="sg-tour-btn"
              aria-label={muted ? "Unmute the tour" : "Mute the tour"}
              aria-pressed={muted}
              onClick={toggleMute}
            >
              {muted ? <VolumeX className="size-4" aria-hidden="true" /> : <Volume2 className="size-4" aria-hidden="true" />}
            </button>
            <button
              type="button"
              className="sg-tour-btn"
              aria-label="Captions"
              aria-pressed={captions}
              data-on={captions || undefined}
              onClick={() => setCaptions((c) => !c)}
            >
              <span className="sg-tour-cc" aria-hidden="true">
                CC
              </span>
            </button>
            <button type="button" className="sg-tour-btn" aria-label="Close the tour" onClick={close}>
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>
        </section>
        </>,
        host,
      ) : null}
    </>
  );
}
