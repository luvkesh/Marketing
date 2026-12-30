"use client";

import { Play, Volume2, VolumeX } from "lucide-react";
import Image from "next/image";
import { useCallback, useEffect, useRef, useState } from "react";

import { announceSound, onOtherSound } from "@/lib/landing-sound";
import { VIDEO_TOUR, type VideoPart, videoPartAt } from "@/lib/site";

/** The visitor asked their browser to use less data. */
function savingData(): boolean {
  const nav = navigator as Navigator & { connection?: { saveData?: boolean } };
  return nav.connection?.saveData === true;
}

/** Visitors who asked for less motion or less data: nothing starts by itself for them. */
function wantsCalm(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches || savingData();
}

/**
 * The product video at the top of the landing page (lib/site.ts VIDEO_TOUR): under two
 * minutes, telling the problem, introducing the AI team, then the steps and the result, with
 * real actions recorded in the app itself. A warm voice talks over quiet music, and each part's short words are written
 * on the picture.
 *
 * It is built to cost the page nothing until it is watched. The first picture is an ordinary
 * image, so the page paints as fast as it did with the screenshot. The video file is not
 * asked for until the page has finished loading and the video is on screen, or the visitor
 * presses Play. It never starts by itself for visitors who asked for less motion or less
 * data. It stops when scrolled away, and once the visitor pauses it, it stays paused.
 *
 * The player is the browser's own (owner, 2026-12-20: "Use a more traditional video player -
 * that the user can scrub through, pause and play, put in full screen, etc."). Once the video
 * has started, its controls are the ones every visitor already knows on their device: play
 * and pause, the bar to move through it, the time, the volume and full screen, with the
 * keyboard and on a phone too. Before that the first picture carries one large Play button.
 * Nothing of ours sits on the moving picture, so nothing can cover the browser's controls,
 * which are in a different place in each browser.
 *
 * Sound is the visitor's choice. Browsers refuse to start a video with sound by itself, and
 * a page that talks unasked is rude, so it plays silently in a loop until the visitor asks to
 * hear it. Pressing Play on the first picture is such a press. So is "Turn sound on" under
 * the video: it starts again from its first word. Either way it is heard once through, after
 * which the page goes back to the quiet loop. The player's own volume button works too, from
 * where the video is. Scrolling away, or starting the audio tour, turns the sound off again.
 */
export function LandingVideo() {
  const video = useRef<HTMLVideoElement>(null);
  const [started, setStarted] = useState(false);
  const [sound, setSound] = useState(false);
  const [now, setNow] = useState<VideoPart | undefined>(undefined);
  // Set when the visitor pauses it, so scrolling back does not start it again.
  const stopped = useRef(false);
  // Set just before the page itself pauses it (scrolled away), so that is not taken for the visitor's pause.
  const pausedByPage = useRef(false);
  // Whether it can be heard, as this component last left it. The player's own volume button
  // changes the element behind our back; `volumeChanged` compares the two.
  const heard = useRef(false);

  /** Back to the silent loop. Safe to call when the sound is already off. */
  const quiet = useCallback(() => {
    const el = video.current;
    if (!el || el.muted) return;
    heard.current = false;
    el.muted = true;
    el.loop = true;
    setSound(false);
  }, []);

  useEffect(() => onOtherSound("video", quiet), [quiet]);

  useEffect(() => {
    const el = video.current;
    if (!el || !("IntersectionObserver" in window)) return;
    const calm = wantsCalm();
    const seen = new IntersectionObserver(
      (entries) => {
        // A busy browser reports several moves in one go, oldest first: only the newest says
        // where the video is now.
        const entry = entries[entries.length - 1];
        if (!entry) return;
        if (!entry.isIntersecting) {
          // A visitor who moved it into its own small window, or made it fill the screen, is
          // still watching it. iPhone Safari's own video full screen sets only
          // webkitDisplayingFullscreen, not document.fullscreenElement.
          const iphoneFull = (el as HTMLVideoElement & { webkitDisplayingFullscreen?: boolean }).webkitDisplayingFullscreen === true;
          if (document.pictureInPictureElement === el || document.fullscreenElement === el || iphoneFull) return;
          // Out of sight it stops, and it does not start talking again when it comes back.
          quiet();
          if (!el.paused) {
            pausedByPage.current = true;
            el.pause();
          }
        } else if (!calm && !stopped.current) void el.play().catch(() => undefined);
      },
      { threshold: 0.5 },
    );
    const watch = () => seen.observe(el);
    if (document.readyState === "complete") watch();
    else window.addEventListener("load", watch, { once: true });
    return () => {
      window.removeEventListener("load", watch);
      seen.disconnect();
    };
  }, [quiet]);

  /** Starts it with its sound, from where it is: only ever called from a press. */
  function listen(el: HTMLVideoElement): void {
    // Set on the element here, inside the press, because browsers only allow sound that a
    // press asked for. The audio tour is told first, so the two never talk at once.
    announceSound("video");
    heard.current = true;
    el.muted = false;
    el.loop = false;
    stopped.current = false;
    setSound(true);
    void el.play().catch(() => undefined);
  }

  /** The large Play button on the first picture: a visitor who presses Play expects to hear it. */
  function start(): void {
    const el = video.current;
    if (el) listen(el);
  }

  /** The switch under the video. On: the commentary from its first word, once through. */
  function toggleSound(): void {
    const el = video.current;
    if (!el) return;
    if (!el.muted) {
      quiet();
      return;
    }
    el.currentTime = 0;
    listen(el);
  }

  /** The player's own volume button, or ours: keep the loop, the switch and the tour in step. */
  function volumeChanged(el: HTMLVideoElement): void {
    const on = !el.muted;
    if (on === heard.current) return;
    heard.current = on;
    if (on && !el.paused) announceSound("video");
    el.loop = !on;
    setSound(on);
  }

  /** The visitor's own pause is kept; the page's pause (scrolled away) and the end are not one. */
  function paused(el: HTMLVideoElement): void {
    if (pausedByPage.current) pausedByPage.current = false;
    else if (!el.ended) stopped.current = true;
  }

  function played(el: HTMLVideoElement): void {
    stopped.current = false;
    pausedByPage.current = false;
    if (!el.muted) announceSound("video");
  }

  /** Reached only with the sound on, because the silent video loops. */
  function ended(): void {
    const el = video.current;
    if (!el) return;
    quiet();
    el.currentTime = 0;
    if (wantsCalm()) el.pause();
    else void el.play().catch(() => undefined);
  }

  return (
    <figure>
      {/* One rounded box from the library; its ring is drawn over the picture's own edge. On a
          phone held sideways it is narrowed so the whole 16:10 picture fits under the header. */}
      <div className="mos-frame sg-video [@media(orientation:landscape)_and_(max-height:500px)]:mx-auto [@media(orientation:landscape)_and_(max-height:500px)]:max-w-[calc((100svh_-_5rem)*1.6)]">
        <Image
          src={VIDEO_TOUR.poster}
          alt="AutoGrow X guided setup on a demo business: choosing marketing goals such as more sales, more website visitors and showing up in Google search"
          width={VIDEO_TOUR.width}
          height={VIDEO_TOUR.height}
          unoptimized
          loading="eager"
          fetchPriority="high"
          sizes="(min-width: 1024px) 1024px, 100vw"
          className="h-auto w-full"
        />
        {/* The browser's own controls, once it has started: before that the first picture has
            one Play button, and two would sit on top of each other on a phone. */}
        <video
          ref={video}
          width={VIDEO_TOUR.width}
          height={VIDEO_TOUR.height}
          poster={VIDEO_TOUR.poster}
          controls={started}
          controlsList="nodownload"
          muted={!sound}
          loop={!sound}
          playsInline
          preload="none"
          aria-label={`${VIDEO_TOUR.title}. It plays without sound until you turn the sound on; its words are written below.`}
          onPlaying={() => setStarted(true)}
          onPlay={(event) => played(event.currentTarget)}
          onPause={(event) => paused(event.currentTarget)}
          onVolumeChange={(event) => volumeChanged(event.currentTarget)}
          onEnded={ended}
          onTimeUpdate={(event) => setNow(videoPartAt(event.currentTarget.currentTime))}
        >
          {/* A wide screen gets the sharp file and a phone the lighter one, which is as sharp as
              its screen. The codec is named so a browser that cannot play a file skips to the
              next one unasked. */}
          <source
            src={VIDEO_TOUR.mp4}
            media="(min-width: 768px)"
            type='video/mp4; codecs="avc1.640032, mp4a.40.2"'
          />
          <source src={VIDEO_TOUR.small} type='video/mp4; codecs="avc1.640028, mp4a.40.2"' />
          <source src={VIDEO_TOUR.webm} type='video/webm; codecs="vp9, opus"' />
        </video>
        {started ? null : (
          <button type="button" onClick={start} className="sg-video-btn" aria-label="Play the video">
            <Play className="size-7 translate-x-0.5" aria-hidden="true" />
          </button>
        )}
      </div>
      {/* Under the picture, not on it, with its words, so nobody has to guess that the video
          talks. It keeps one size for both labels. */}
      <p className="mt-4 flex justify-center">
        <button
          type="button"
          onClick={toggleSound}
          className="sg-btn sg-btn-ghost h-10 min-w-[11rem] px-5 text-sm"
          aria-pressed={sound}
        >
          {sound ? <Volume2 className="size-4" aria-hidden="true" /> : <VolumeX className="size-4" aria-hidden="true" />}
          {sound ? "Turn sound off" : "Turn sound on"}
        </button>
      </p>
      <figcaption>
        {/* On a phone the words on the picture are too small to read, so they are repeated here. */}
        <p className="sg-muted mx-auto mt-5 min-h-[4.25rem] max-w-md text-[0.9375rem] leading-snug md:hidden" aria-hidden="true">
          <span className="sg-video-now font-semibold">{now ? now.title : "See how it works."}</span>{" "}
          {now ? now.text : "Press play to watch."}
        </p>
        <div className="sr-only">
          <p>
            {VIDEO_TOUR.title}: a video of under two minutes, with a voice and music. It tells the problem, introduces
            the AI team, then shows the steps and the result. Its app scenes are real actions on a demo business. What
            the voice says:
          </p>
          <ol>
            {VIDEO_TOUR.parts.map((item) => (
              <li key={item.start}>{item.say}</li>
            ))}
          </ol>
        </div>
      </figcaption>
    </figure>
  );
}
