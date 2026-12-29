"use client";

import { Pause, Play, RotateCcw } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

/**
 * An example that explains itself (owner, 2026-12-27: "The current version requires a lot of
 * user interaction to understand the concepts, interactions should be kind of optional").
 *
 * Beside each example sit a few plain sentences, its beats. When the example comes into view it
 * plays them one at a time, by itself: the example moves to that moment and the sentence beside
 * it lights up. A visitor who only scrolls sees the whole idea. A visitor who touches the example
 * takes over: it stops playing and is theirs to try. It plays once, never in a loop, and a
 * visitor who asked for less motion gets the sentences and a still example, with a button to
 * play it.
 *
 * Styles: packages/ui/src/css/landing-explainer.css (classes sgx-*).
 */

export type Beat = {
  /** What the example shows at this moment, in a sentence or two. */
  say: string;
  /** How long this moment stays on screen, in milliseconds. */
  ms: number;
};

type Playback = {
  /** The beat on screen, or null before the first play. */
  beat: number | null;
  /** Goes up on every fresh play, so a demo resets even when the beat number is the same. */
  run: number;
};

const PlaybackContext = createContext<Playback>({ beat: null, run: 0 });

/**
 * For a demo inside an Explainer: calls `show(beat)` each time the playback moves to a beat.
 * Outside an Explainer it never calls, so a demo still works on its own.
 */
export function useBeat(show: (beat: number) => void | (() => void)): void {
  const { beat, run } = useContext(PlaybackContext);
  const latest = useRef(show);
  useEffect(() => {
    latest.current = show;
  });
  useEffect(() => {
    if (beat === null) return;
    return latest.current(beat) ?? undefined;
  }, [beat, run]);
}

type State = "waiting" | "playing" | "done" | "stopped";

function lessMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The words under the beats for each state of the playback. */
export function playbackNote(state: State): string {
  if (state === "playing") return "Playing by itself. Touch the example to try it yourself.";
  if (state === "done") return "That's it. Try it yourself, or play it again.";
  if (state === "stopped") return "It's yours to try.";
  return "Plays by itself when it's on screen.";
}

export function Explainer({
  head,
  beats,
  children,
  flip = false,
  dark = false,
  tile = false,
  label,
}: {
  /** The heading block: eyebrow, title and lead, drawn by the page. */
  head: ReactNode;
  beats: readonly Beat[];
  children: ReactNode;
  /** Example on the left and words on the right, so a run of explainers zig-zags. */
  flip?: boolean;
  /** Light words, for a dark band. */
  dark?: boolean;
  /**
   * Apple-style tile (owner, 2026-12-29: "too content heavy"): the heading on top, the example
   * under it, and one line under the example that shows only the moment on screen, instead of
   * the whole numbered list beside it.
   */
  tile?: boolean;
  /** What the example is, for screen readers: "Example: setting up a business". */
  label: string;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<State>("waiting");
  const [playback, setPlayback] = useState<Playback>({ beat: null, run: 0 });
  const [visible, setVisible] = useState(false);

  const started = useRef(false);
  const play = useCallback(() => {
    started.current = true;
    setPlayback((p) => ({ beat: 0, run: p.run + 1 }));
    setState("playing");
  }, []);

  // Starts the first time at least half of it is on screen; holds still while it is off screen.
  useEffect(() => {
    const el = root.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const seen = new IntersectionObserver(
      ([entry]) => {
        const on = Boolean(entry?.isIntersecting);
        setVisible(on);
        if (on && !started.current && !lessMotion()) play();
      },
      { threshold: 0.45 },
    );
    seen.observe(el);
    return () => seen.disconnect();
  }, [play]);

  // Moves to the next beat when this one has had its time.
  useEffect(() => {
    if (state !== "playing" || !visible || playback.beat === null) return;
    const now = playback.beat;
    const timer = window.setTimeout(() => {
      if (now + 1 >= beats.length) setState("done");
      else setPlayback((p) => ({ ...p, beat: now + 1 }));
    }, beats[now]?.ms ?? 3000);
    return () => window.clearTimeout(timer);
  }, [state, visible, playback, beats]);

  // A visitor's own press, key or drag inside the example hands it to them.
  const takeOver = () => setState((s) => (s === "playing" ? "stopped" : s));
  const lit = state === "playing" ? playback.beat : null;

  const beatList = (
    <ol className="sgx-beats">
      {beats.map((b, i) => (
        <li
          key={b.say}
          className="sgx-beat"
          aria-current={lit === i ? "step" : undefined}
          data-past={lit !== null && i < lit ? "" : undefined}
          style={{ "--ms": `${b.ms}ms` } as React.CSSProperties}
        >
          <span className="sgx-beat-n" aria-hidden="true">
            {i + 1}
          </span>
          <span className="sgx-beat-say">{b.say}</span>
        </li>
      ))}
    </ol>
  );
  const controls = (
    <div className="sgx-play">
      {state === "playing" ? (
        <button type="button" className="sgx-play-btn" onClick={() => setState("stopped")}>
          <Pause className="size-3.5" aria-hidden="true" /> Pause
        </button>
      ) : (
        <button type="button" className="sgx-play-btn" onClick={play}>
          {state === "waiting" ? (
            <Play className="size-3.5" aria-hidden="true" />
          ) : (
            <RotateCcw className="size-3.5" aria-hidden="true" />
          )}
          {state === "waiting" ? "Play it for me" : "Play it again"}
        </button>
      )}
      <span className="sgx-play-note">{playbackNote(state)}</span>
    </div>
  );
  const demo = (
    <div
      className="sgx-demo"
      role="group"
      aria-label={label}
      data-playing={state === "playing" ? "" : undefined}
      onPointerDownCapture={takeOver}
      onKeyDownCapture={takeOver}
      onDragStartCapture={takeOver}
    >
      <PlaybackContext.Provider value={playback}>{children}</PlaybackContext.Provider>
    </div>
  );

  if (tile) {
    return (
      <div ref={root} className={`sgx sgx-tile ${dark ? "sgx-dark" : ""}`}>
        <div className="sgx-head">{head}</div>
        {demo}
        <div className="sgx-caption" data-lit={lit === null ? undefined : ""}>
          {beatList}
          {controls}
        </div>
      </div>
    );
  }

  return (
    <div ref={root} className={`sgx ${flip ? "sgx-flip" : ""} ${dark ? "sgx-dark" : ""}`}>
      <div className="sgx-words">
        <div className="sgx-head">{head}</div>
        {beatList}
        {controls}
      </div>
      {demo}
    </div>
  );
}
