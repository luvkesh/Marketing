"use client";

import { Button, Card, Segmented } from "@mos/ui";
import { useRouter } from "next/navigation";
import { type CSSProperties, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { clock, RESUME_COOKIE, resumeAt, resumeValue, said, UP_NEXT_SECONDS, type Video } from "@/lib/academy";
import { DEFAULT_LOCALE, type Locale, translator } from "@/lib/i18n";
import { cookieValue, writeCookie } from "@/lib/nav-state";

/** What a video offers when it ends: the next lesson, or the way back after the last one. */
export interface UpNext {
  href: string;
  /** "Up next · Lesson 8 of 49". */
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
 *
 * A film may come in two shapes: wide, and tall for a phone held upright (owner, 2026-12-29:
 * lessons "like YouTube shots"). Both say the same words at the same times, so the subtitles,
 * the chapters and the place kept are the same.
 *
 * A film that cannot be loaded (its link has expired, or the file is not there) is asked for
 * again once with fresh links; if it still fails the player says so instead of showing a dead
 * frame. Where the film was left is kept in a cookie, so a reload or a visit later carries on.
 */

/** Sound, speed and subtitles: carried over when the film is swapped (another language). */
interface Settings {
  muted: boolean;
  volume: number;
  rate: number;
  captions: boolean;
}

type FullscreenVideo = HTMLVideoElement & {
  webkitDisplayingFullscreen?: boolean;
  webkitExitFullscreen?: () => void;
};

const SAVE_EVERY_SECONDS = 5;

/** A phone held upright: a film with a tall copy plays that one there (packages/ui frame.css
 * gives its frame the same shape under the same words). */
const UPRIGHT_PHONE = "(max-width: 640px) and (orientation: portrait)";

/** Whether this is a phone held upright; null while the server draws the page and cannot know. */
function useUprightPhone(): boolean | null {
  return useSyncExternalStore(
    (changed) => {
      const media = window.matchMedia(UPRIGHT_PHONE);
      media.addEventListener("change", changed);
      return () => media.removeEventListener("change", changed);
    },
    () => window.matchMedia(UPRIGHT_PHONE).matches,
    () => null,
  );
}

export function AcademyPlayer({
  video,
  start,
  asked,
  locale = DEFAULT_LOCALE,
  autoPlay = false,
  next,
  onWatched,
}: {
  video: Video;
  start: string;
  /** The language chosen in the address (?lang=): the next lesson opens in it too, even
   * when this film did not speak it. */
  asked?: string;
  /** The language of the player's own words. */
  locale?: Locale;
  /** Start playing at once: the person came here from the lesson before. */
  autoPlay?: boolean;
  next?: UpNext;
  /** Called once when the film has played to its end. */
  onWatched?: () => Promise<void>;
}) {
  const t = translator(locale);
  const router = useRouter();
  const el = useRef<FullscreenVideo>(null);
  // The links are short-lived. The player keeps the ones it started with, so the film playing
  // is never swapped under the viewer, and takes the page's fresh ones only when a film fails
  // to load (an expired link) and it has asked the page for new ones.
  const [film, setFilm] = useState(video);
  const [lang, setLang] = useState(start);
  // Bumped to load the film again (fresh links, same place).
  const [load, setLoad] = useState(0);
  const [failed, setFailed] = useState(false);
  // The film ended in full screen: the next lesson waits for the person instead of counting.
  const [held, setHeld] = useState(false);
  const retried = useRef(false);
  const fresh = useRef(false);
  const carry = useRef<Settings | null>(null);
  const saved = useRef(0);
  const [now, setNow] = useState(0);
  const [ended, setEnded] = useState(false);
  // Seconds until the next lesson opens by itself; null when no count is running.
  const [left, setLeft] = useState<number | null>(null);
  const resume = useRef<number | null>(null);
  // The language the next lesson opens in: the one asked for, or the one switched to here.
  const chosen = useRef<string | undefined>(asked);
  const started = useRef(false);
  const watched = useRef(false);
  // The lesson being marked finished, while that is still on its way to the server.
  const marking = useRef<Promise<void> | null>(null);
  const leaving = useRef(false);
  const track = film.tracks.find((t) => t.language === lang) ?? film.tracks[0];
  const upright = useUprightPhone();

  function open() {
    if (!next || leaving.current) return;
    leaving.current = true;
    setLeft(null);
    const query = new URLSearchParams();
    if (chosen.current) query.set("lang", chosen.current);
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

  // Marking can be done again after "mark as not finished" (the page then hands a new one).
  const canMark = Boolean(onWatched);
  useEffect(() => {
    if (canMark) watched.current = false;
  }, [canMark]);

  // The page's fresh links arrived after a failed load: load the film again with them.
  useEffect(() => {
    if (!fresh.current) return;
    fresh.current = false;
    setFilm(video);
    setLoad((n) => n + 1);
  }, [video]);

  if (!track) return null;
  const playing = track.language;
  const tall = track.tall;
  // The browser picks the film by the screen (<source media>), but a poster has no such choice:
  // with a tall copy it waits until the screen is known, so the wrong shape never shows first.
  const wide = film.summary.poster_url;
  const poster = !tall ? wide : upright === null ? null : upright ? (tall.poster_url ?? wide) : wide;

  function settingsOf(v: HTMLVideoElement): Settings {
    const subtitles = [...v.textTracks].find((x) => x.kind === "subtitles");
    return { muted: v.muted, volume: v.volume, rate: v.playbackRate, captions: subtitles?.mode === "showing" };
  }

  function apply(v: HTMLVideoElement, settings: Settings) {
    v.muted = settings.muted;
    v.volume = settings.volume;
    v.playbackRate = settings.rate;
    for (const x of v.textTracks) if (x.kind === "subtitles") x.mode = settings.captions ? "showing" : "disabled";
  }

  function remember(v: HTMLVideoElement) {
    if (!v.currentTime) return;
    writeCookie(RESUME_COOKIE, resumeValue(film.summary.id, playing, v.currentTime));
  }

  /** The film or its link failed: ask the page once for fresh links, then say so plainly. */
  function loadFailed() {
    if (fresh.current) return; // already asking for fresh links
    if (retried.current) {
      setFailed(true);
      setLeft(null);
      return;
    }
    retried.current = true;
    const v = el.current;
    if (v) {
      if (v.currentTime) resume.current = v.currentTime;
      carry.current = settingsOf(v);
    }
    fresh.current = true;
    router.refresh();
    // Should the page answer with nothing new, load the film again all the same.
    window.setTimeout(() => {
      if (!fresh.current) return;
      fresh.current = false;
      setLoad((n) => n + 1);
    }, 10_000);
  }

  function retry() {
    retried.current = false;
    setFailed(false);
    loadFailed();
  }

  const starts = film.chapters.map((c) => c.start[track.language] ?? 0);
  const current = starts.reduce((at, s, i) => (now >= s ? i : at), 0);

  function switchTo(nextLang: string) {
    if (nextLang === lang) return;
    const chapter = film.chapters[current];
    resume.current = chapter ? (chapter.start[nextLang] ?? 0) : 0;
    if (el.current) carry.current = settingsOf(el.current);
    chosen.current = nextLang;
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
    if (cookieValue(document.cookie, RESUME_COOKIE).startsWith(`${film.summary.id}|`)) writeCookie(RESUME_COOKIE, null);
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
    // In full screen the panel over the frame cannot be seen: leave full screen and let the
    // person choose, rather than counting down to a page they never saw offered.
    const v = el.current;
    const full = Boolean(document.fullscreenElement) || Boolean(v?.webkitDisplayingFullscreen);
    if (full) {
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
      v?.webkitExitFullscreen?.();
      setHeld(true);
    } else if (next?.auto) setLeft(UP_NEXT_SECONDS);
  }

  function stay() {
    setEnded(false);
    setLeft(null);
    setHeld(false);
  }

  return (
    <div className="flex flex-col gap-6 @[52rem]/main:flex-row @[52rem]/main:items-start">
      <div className="flex min-w-0 flex-1 flex-col gap-4">
        <div className={tall ? "mos-frame mos-frame-tall" : "mos-frame"}>
          <video
            key={`${track.language}-${load}`}
            ref={el}
            controls
            playsInline
            preload="metadata"
            crossOrigin="anonymous"
            poster={poster ?? undefined}
            controlsList="nodownload"
            aria-label={said(film.summary.title, track.language)}
            onLoadedMetadata={(event) => {
              const v = event.currentTarget;
              if (carry.current) {
                apply(v, carry.current);
                carry.current = null;
              }
              if (resume.current !== null) {
                v.currentTime = resume.current;
                resume.current = null;
                void v.play().catch(() => undefined);
              } else if (!started.current) {
                // Carry on where this film was left last time (a reload, or a later visit).
                const at = resumeAt(cookieValue(document.cookie, RESUME_COOKIE), film.summary.id, track.language, v.duration);
                if (at !== null) v.currentTime = at;
                // The browser may refuse (no tap on this page yet): the poster and its play
                // button are there, so nothing looks broken.
                if (autoPlay) void v.play().catch(() => undefined);
              }
              started.current = true;
            }}
            onTimeUpdate={(event) => {
              const v = event.currentTarget;
              setNow(v.currentTime);
              if (Math.abs(v.currentTime - saved.current) >= SAVE_EVERY_SECONDS) {
                saved.current = v.currentTime;
                remember(v);
              }
            }}
            onPause={(event) => {
              if (!event.currentTarget.ended) remember(event.currentTarget);
            }}
            onPlaying={() => {
              // It plays: a later failure (a link that expired since) may ask for fresh ones again.
              retried.current = false;
            }}
            onPlay={() => {
              if (ended) stay();
            }}
            onEnded={finishedWatching}
            onError={loadFailed}
          >
            {/* With a <source>, a film that cannot be fetched reports it here, not on <video>. */}
            {tall && <source src={tall.video_url} type="video/mp4" media={UPRIGHT_PHONE} onError={loadFailed} />}
            <source src={track.video_url} type="video/mp4" onError={loadFailed} />
            <track kind="subtitles" src={track.captions_url} srcLang={track.language} label={track.name} />
            <track kind="chapters" src={track.chapters_url} srcLang={track.language} label={track.name} />
          </video>
          {ended && next && (
            <div className="mos-upnext" role="group" aria-label={t("academy.player.next_group")} data-testid="up-next">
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
                {left !== null ? t("academy.player.starts_in", { seconds: UP_NEXT_SECONDS }) : ""}
                {held ? t("academy.player.fullscreen") : ""}
              </p>
              <div className="mos-upnext-actions">
                <Button type="button" onClick={open}>
                  {next.action}
                </Button>
                <Button type="button" variant="secondary" onClick={stay}>
                  {left !== null ? t("academy.player.cancel") : t("academy.player.stay")}
                </Button>
              </div>
            </div>
          )}
        </div>
        {failed && (
          <Card role="alert" className="flex flex-wrap items-center justify-between gap-4" data-testid="video-failed">
            <p className="text-[0.9375rem]">
              {t("academy.player.failed")}{" "}
              {next ? t("academy.player.failed.lesson") : t("academy.player.failed.later")}
            </p>
            <Button type="button" variant="secondary" onClick={retry}>
              {t("academy.player.retry")}
            </Button>
          </Card>
        )}
        {onWatched && !failed && <p className="text-[0.8125rem] text-fg-muted">{t("academy.player.marks_on_end")}</p>}
        {film.tracks.length > 1 && (
          <Segmented
            name="language"
            legend={t("academy.player.language")}
            value={track.language}
            onValueChange={(value, checked) => checked && switchTo(value)}
            options={film.tracks.map((t) => ({ value: t.language, label: t.name }))}
          />
        )}
      </div>
      {film.chapters.length > 0 && (
        <nav aria-label={t("academy.player.chapters")} className="@[52rem]/main:w-72">
          <h2 className="mb-2 font-medium">{t("academy.player.chapters")}</h2>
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
