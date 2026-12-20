"use client";

import { Pause, Play, Volume2, VolumeX } from "lucide-react";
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
 * Sound is the visitor's choice. Browsers refuse to start a video with sound by itself, and
 * a page that talks unasked is rude, so it plays silently in a loop until "Turn sound on" is
 * pressed. Then it starts again from its first word and is heard once through, after which
 * the page goes back to the quiet loop. Scrolling away, or starting the audio tour, turns
 * the sound off again.
 */
export function LandingVideo() {
  const video = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  const [started, setStarted] = useState(false);
  const [sound, setSound] = useState(false);
  const [now, setNow] = useState<VideoPart | undefined>(undefined);
  // Set when the visitor presses Pause, so scrolling back does not start it again.
  const stopped = useRef(false);

  /** Back to the silent loop. Safe to call when the sound is already off. */
  const quiet = useCallback(() => {
    const el = video.current;
    if (!el || el.muted) return;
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
          // Out of sight it stops, and it does not start talking again when it comes back.
          quiet();
          el.pause();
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

  function toggle(): void {
    const el = video.current;
    if (!el) return;
    if (el.paused || el.ended) {
      stopped.current = false;
      if (!el.muted) announceSound("video");
      void el.play().catch(() => undefined);
    } else {
      stopped.current = true;
      el.pause();
    }
  }

  function toggleSound(): void {
    const el = video.current;
    if (!el) return;
    if (!el.muted) {
      quiet();
      return;
    }
    // Set on the element here, inside the press, because browsers only allow sound that a
    // press asked for. The commentary is heard from its first word, once through.
    announceSound("video");
    el.muted = false;
    el.loop = false;
    el.currentTime = 0;
    stopped.current = false;
    setSound(true);
    void el.play().catch(() => undefined);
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
      <div className="sg-shot">
        <div className="sg-video">
          <Image
            src={VIDEO_TOUR.poster}
            alt="Super Grow OS guided setup on a demo business: choosing marketing goals such as more sales, more website visitors and showing up in Google search"
            width={VIDEO_TOUR.width}
            height={VIDEO_TOUR.height}
            unoptimized
            loading="eager"
            fetchPriority="high"
            sizes="(min-width: 1024px) 1024px, 100vw"
            className="h-auto w-full"
          />
          <video
            ref={video}
            className={started ? "opacity-100" : "opacity-0"}
            width={VIDEO_TOUR.width}
            height={VIDEO_TOUR.height}
            muted={!sound}
            loop={!sound}
            playsInline
            preload="none"
            aria-label={`${VIDEO_TOUR.title}. It plays without sound until you turn the sound on; its words are written below.`}
            onPlaying={() => {
              setStarted(true);
              setPlaying(true);
            }}
            onPause={() => setPlaying(false)}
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
          <button type="button" onClick={toggleSound} className="sg-video-sound" aria-pressed={sound}>
            {sound ? <Volume2 className="size-4" aria-hidden="true" /> : <VolumeX className="size-4" aria-hidden="true" />}
            {sound ? "Turn sound off" : "Turn sound on"}
          </button>
          <button
            type="button"
            onClick={toggle}
            className={`sg-video-btn ${playing ? "sg-video-btn-small" : ""}`}
            aria-label={playing ? "Pause the video" : "Play the video"}
          >
            {playing ? (
              <Pause className="size-4" aria-hidden="true" />
            ) : (
              <Play className="size-7 translate-x-0.5" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>
      <figcaption>
        {/* On a phone the words on the picture are too small to read, so they are repeated here. */}
        <p className="sg-muted mx-auto mt-5 min-h-[4.25rem] max-w-md text-[15px] leading-snug md:hidden" aria-hidden="true">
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
