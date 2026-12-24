"use client";

import { Button, Segmented } from "@mos/ui";
import { useRouter } from "next/navigation";
import { type CSSProperties, useEffect, useRef, useState } from "react";

import { clock, said, UP_NEXT_SECONDS, type Video } from "@/lib/academy";

/** What a video offers when it ends: the next lesson, or the way back after the last one. */
export interface UpNext {
  href: string;
  /** "Up next · Lesson 8 of 48". */
  kicker: string;
  title: string;
  /** What the button that opens it says. */
  action: string;
  /** Open it by itself after a short count the person can cancel (it starts playing). */
  auto: boolean;
}

/**
 * One Academy or explainer video: the browser's own player with subtitles, a language switch
 * and the chapter list. Each language has its own voice and timing, so switching language
 * starts the new one at the same chapter.
 *
 * A lesson of a course also knows what comes next (owner, 2026-12-22: "the user should look
 * forward to finish all of them in 1 go"): when the film ends the lesson is marked finished
 * (`onWatched`), and the next lesson is offered over the frame and opens after a short count
 * unless the person cancels.
 */
export function AcademyPlayer({
  video,
  start,
  languageAsked = false,
  autoPlay = false,
  next,
  onWatched,
}: {
  video: Video;
  start: string;
  /** The language was chosen in the address (?lang=): the next lesson opens in it too. */
  languageAsked?: boolean;
  /** Start playing at once: the person came here from the lesson before. */
  autoPlay?: boolean;
  next?: UpNext;
  /** Called once when the film has played to its end. */
  onWatched?: () => Promise<void>;
}) {
  const router = useRouter();
  const el = useRef<HTMLVideoElement>(null);
  // The links are short-lived and new on every render of the page (a language switch, a
  // lesson marked finished). The player keeps the ones it started with, so the film playing
  // is never swapped under the viewer.
  const [film] = useState(video);
  const [lang, setLang] = useState(start);
  const [now, setNow] = useState(0);
  const [ended, setEnded] = useState(false);
  // Seconds until the next lesson opens by itself; null when no count is running.
  const [left, setLeft] = useState<number | null>(null);
  const resume = useRef<number | null>(null);
  const chosen = useRef(languageAsked);
  const started = useRef(false);
  const watched = useRef(false);
  // The lesson being marked finished, while that is still on its way to the server.
  const marking = useRef<Promise<void> | null>(null);
  const leaving = useRef(false);
  const track = film.tracks.find((t) => t.language === lang) ?? film.tracks[0];

  function open() {
    if (!next || leaving.current) return;
    leaving.current = true;
    setLeft(null);
    const query = new URLSearchParams();
    if (chosen.current) query.set("lang", lang);
    if (next.auto) query.set("autoplay", "1");
    const q = query.toString();
    const href = q ? `${next.href}?${q}` : next.href;
    // Leave only once this lesson is marked: the next page then counts it, and the answer
    // to the marking never arrives on a page that has already changed.
    void (marking.current ?? Promise.resolve()).finally(() => router.push(href));
  }

  useEffect(() => {
    if (left === null) return;
    if (left <= 0) {
      open();
      return;
    }
    const tick = window.setTimeout(() => setLeft((s) => (s === null ? null : s - 1)), 1000);
    return () => window.clearTimeout(tick);
    // `open` reads refs and the current language only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [left]);

  // "autoplay" is for this arrival only: a reload or a shared link should not start by itself.
  useEffect(() => {
    if (!autoPlay) return;
    const url = new URL(window.location.href);
    if (!url.searchParams.has("autoplay")) return;
    url.searchParams.delete("autoplay");
    window.history.replaceState(null, "", url);
  }, [autoPlay]);

  if (!track) return null;

  const starts = film.chapters.map((c) => c.start[track.language] ?? 0);
  const current = starts.reduce((at, s, i) => (now >= s ? i : at), 0);

  function switchTo(nextLang: string) {
    if (nextLang === lang) return;
    const chapter = film.chapters[current];
    resume.current = chapter ? (chapter.start[nextLang] ?? 0) : 0;
    chosen.current = true;
    setLang(nextLang);
    setEnded(false);
    setLeft(null);
    // The page reads the language too (the lesson's class is written in each): ask for it
    // again in the new one, without leaving or scrolling.
    const url = new URL(window.location.href);
    url.searchParams.set("lang", nextLang);
    url.searchParams.delete("autoplay");
    router.replace(`${url.pathname}${url.search}`, { scroll: false });
  }

  function seek(seconds: number) {
    const v = el.current;
    if (!v) return;
    v.currentTime = seconds;
    void v.play().catch(() => undefined);
  }

  function finishedWatching() {
    setEnded(true);
    if (onWatched && !watched.current) {
      watched.current = true;
      // If marking fails the lesson simply stays unfinished: the button below still works.
      marking.current = onWatched()
        .catch(() => {
          watched.current = false;
        })
        .finally(() => {
          marking.current = null;
        });
    }
    if (next?.auto) setLeft(UP_NEXT_SECONDS);
  }

  function stay() {
    setEnded(false);
    setLeft(null);
  }

  return (
    <div className="flex flex-col gap-6 @[52rem]/main:flex-row @[52rem]/main:items-start">
      <div className="flex min-w-0 flex-1 flex-col gap-4">
        <div className="mos-frame">
          <video
            key={track.language}
            ref={el}
            controls
            playsInline
            preload="metadata"
            crossOrigin="anonymous"
            poster={film.summary.poster_url ?? undefined}
            controlsList="nodownload"
            aria-label={said(film.summary.title, track.language)}
            onLoadedMetadata={(event) => {
              if (resume.current !== null) {
                event.currentTarget.currentTime = resume.current;
                resume.current = null;
                void event.currentTarget.play().catch(() => undefined);
              } else if (autoPlay && !started.current) {
                // The browser may refuse (no tap on this page yet): the poster and its play
                // button are there, so nothing looks broken.
                void event.currentTarget.play().catch(() => undefined);
              }
              started.current = true;
            }}
            onTimeUpdate={(event) => setNow(event.currentTarget.currentTime)}
            onPlay={() => {
              if (ended) stay();
            }}
            onEnded={finishedWatching}
          >
            <source src={track.video_url} type="video/mp4" />
            <track kind="subtitles" src={track.captions_url} srcLang={track.language} label={track.name} />
            <track kind="chapters" src={track.chapters_url} srcLang={track.language} label={track.name} />
          </video>
          {ended && next && (
            <div className="mos-upnext" role="group" aria-label="What comes next" data-testid="up-next">
              {left !== null && (
                <span
                  className="mos-upnext-count"
                  style={{ "--at": left / UP_NEXT_SECONDS } as CSSProperties}
                  aria-hidden="true"
                >
                  {left}
                </span>
              )}
              <p className="mos-upnext-kicker">{next.kicker}</p>
              <p className="mos-upnext-title">{next.title}</p>
              <p className="sr-only" role="status">
                {left !== null ? `It starts in ${UP_NEXT_SECONDS} seconds. Press Cancel to stay on this lesson.` : ""}
              </p>
              <div className="mos-upnext-actions">
                <Button type="button" onClick={open}>
                  {next.action}
                </Button>
                <Button type="button" variant="secondary" onClick={stay}>
                  {left !== null ? "Cancel" : "Stay here"}
                </Button>
              </div>
            </div>
          )}
        </div>
        {film.tracks.length > 1 && (
          <Segmented
            name="language"
            legend="Language"
            value={track.language}
            onValueChange={(value, checked) => checked && switchTo(value)}
            options={film.tracks.map((t) => ({ value: t.language, label: t.name }))}
          />
        )}
      </div>
      {film.chapters.length > 0 && (
        <nav aria-label="In this video" className="@[52rem]/main:w-72">
          <h2 className="mb-2 font-medium">In this video</h2>
          <ol className="mos-chapters">
            {film.chapters.map((c, i) => (
              <li key={i}>
                <button
                  type="button"
                  className="mos-chapter"
                  aria-current={i === current ? "true" : undefined}
                  onClick={() => seek(starts[i] ?? 0)}
                >
                  <span>{clock(starts[i] ?? 0)}</span>
                  <span>{said(c.title, track.language)}</span>
                </button>
              </li>
            ))}
          </ol>
        </nav>
      )}
    </div>
  );
}
