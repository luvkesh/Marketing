"use client";

import { ChevronLeft, ChevronRight, Pause, Play, Volume2, X } from "lucide-react";
import { createPortal } from "react-dom";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { announceSound, onOtherSound } from "@/lib/landing-sound";
import { TOUR } from "@/lib/site";
import { pickVoice } from "@/lib/voice-guide";

const noSubscribe = () => () => {};
const canSpeak = () => "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";
const cannotSpeak = () => false;

function show(target: string): void {
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.getElementById(target)?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "center" });
}

/**
 * The landing page's audio tour (lib/site.ts TOUR). Nothing plays until the visitor presses
 * "Listen to the tour"; then each step scrolls its part of the page into view and is read
 * aloud with the browser's own speech (Web Speech API), so the page loads no audio file and
 * sends nothing anywhere. The words are also shown in the player, which is the whole tour in
 * a browser that cannot speak. The player is placed at the page's root, because the hero
 * section it is opened from is its own stacking layer and later sections would cover it.
 */
export function LandingTour() {
  const supported = useSyncExternalStore(noSubscribe, canSpeak, cannotSpeak);
  const [index, setIndex] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [host, setHost] = useState<Element | null>(null);
  // Cancelling speech can fire the old utterance's end event; only the newest one may move on.
  const turn = useRef(0);
  const opener = useRef<HTMLButtonElement>(null);
  // Held here because some browsers drop an utterance nobody holds, and its end never arrives.
  const speaking = useRef<SpeechSynthesisUtterance | null>(null);

  const stop = useCallback(() => {
    turn.current += 1;
    if (canSpeak()) window.speechSynthesis.cancel();
  }, []);

  const close = useCallback(() => {
    stop();
    setIndex(null);
    setPaused(false);
    opener.current?.focus();
  }, [stop]);

  const step = index === null ? undefined : TOUR[index];

  useEffect(() => {
    if (!step) return;
    show(step.target);
    if (!supported || paused) return;
    const synth = window.speechSynthesis;
    const mine = (turn.current += 1);
    synth.cancel();
    const utterance = new SpeechSynthesisUtterance(step.say);
    utterance.lang = "en-IN";
    const voice = pickVoice(synth.getVoices(), "en-IN");
    if (voice) utterance.voice = voice;
    utterance.onend = () => {
      if (turn.current !== mine) return;
      setIndex((i) => (i === null || i + 1 >= TOUR.length ? null : i + 1));
    };
    speaking.current = utterance;
    // The product video's commentary goes quiet while the tour talks.
    announceSound("tour");
    synth.speak(utterance);
    return stop;
  }, [step, supported, paused, stop]);

  // And the tour waits, paused, when the visitor turns the video's sound on.
  useEffect(() => onOtherSound("tour", () => setPaused(true)), []);

  useEffect(() => {
    if (index === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pagehide", stop);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pagehide", stop);
    };
  }, [index, close, stop]);

  const go = (to: number) => {
    setPaused(false);
    setIndex(Math.min(Math.max(to, 0), TOUR.length - 1));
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
              {supported ? null : (
                <p className="sg-dim mt-1.5 text-xs">This browser cannot read aloud, so the tour is shown as text.</p>
              )}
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
            {supported ? (
              <button
                type="button"
                className="sg-tour-btn sg-tour-btn-main"
                aria-label={paused ? "Resume the tour" : "Pause the tour"}
                onClick={() => setPaused((p) => !p)}
              >
                {paused ? <Play className="size-5" aria-hidden="true" /> : <Pause className="size-5" aria-hidden="true" />}
              </button>
            ) : null}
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
