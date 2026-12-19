"use client";

import { Pause, Play } from "lucide-react";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";

import { VIDEO_TOUR, type VideoPart, videoPartAt } from "@/lib/site";

/** The visitor asked their browser to use less data. */
function savingData(): boolean {
  const nav = navigator as Navigator & { connection?: { saveData?: boolean } };
  return nav.connection?.saveData === true;
}

/**
 * The product tour at the top of the landing page (lib/site.ts VIDEO_TOUR): a short, silent
 * video of the app itself, with each part's words written on the picture.
 *
 * It is built to cost the page nothing until it is watched. The first picture is an ordinary
 * image, so the page paints as fast as it did with the screenshot. The video file is not
 * asked for until the page has finished loading and the video is on screen, or the visitor
 * presses Play. It never starts by itself for visitors who asked for less motion or less
 * data. It stops when scrolled away, and once the visitor pauses it, it stays paused.
 */
export function LandingVideo() {
  const video = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  const [started, setStarted] = useState(false);
  const [now, setNow] = useState<VideoPart | undefined>(undefined);
  // Set when the visitor presses Pause, so scrolling back does not start it again.
  const stopped = useRef(false);

  useEffect(() => {
    const el = video.current;
    if (!el || !("IntersectionObserver" in window)) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || savingData()) return;
    const seen = new IntersectionObserver(
      ([entry]) => {
        if (!entry) return;
        if (entry.isIntersecting && !stopped.current) void el.play().catch(() => undefined);
        else el.pause();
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
  }, []);

  function toggle(): void {
    const el = video.current;
    if (!el) return;
    if (el.paused) {
      stopped.current = false;
      void el.play().catch(() => undefined);
    } else {
      stopped.current = true;
      el.pause();
    }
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
            muted
            loop
            playsInline
            preload="none"
            aria-label={`${VIDEO_TOUR.title}. A silent video; its words are written below.`}
            onPlaying={() => {
              setStarted(true);
              setPlaying(true);
            }}
            onPause={() => setPlaying(false)}
            onTimeUpdate={(event) => setNow(videoPartAt(event.currentTarget.currentTime))}
          >
            {/* The codec is named so a browser that cannot play it skips to the next file unasked. */}
            <source src={VIDEO_TOUR.mp4} type='video/mp4; codecs="avc1.640028"' />
            <source src={VIDEO_TOUR.webm} type='video/webm; codecs="vp9"' />
          </video>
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
          <span className="sg-video-now font-semibold">{now ? now.title : "A quick look inside."}</span>{" "}
          {now ? now.text : "Press play to watch."}
        </p>
        <div className="sr-only">
          <p>{VIDEO_TOUR.title}: a silent video of the app on a demo business. What it shows:</p>
          <ol>
            {VIDEO_TOUR.parts.map((item) => (
              <li key={item.start}>
                {item.title} {item.text}
              </li>
            ))}
          </ol>
        </div>
      </figcaption>
    </figure>
  );
}
