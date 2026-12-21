"use client";

import { Segmented } from "@mos/ui";
import { useRef, useState } from "react";

import { clock, said, type Video } from "@/lib/academy";

/**
 * One Academy or explainer video: the browser's own player with subtitles, a language switch
 * and the chapter list. Each language has its own voice and timing, so switching language
 * starts the new one at the same chapter.
 */
export function AcademyPlayer({ video, start }: { video: Video; start: string }) {
  const el = useRef<HTMLVideoElement>(null);
  const [lang, setLang] = useState(start);
  const [now, setNow] = useState(0);
  const resume = useRef<number | null>(null);
  const track = video.tracks.find((t) => t.language === lang) ?? video.tracks[0];
  if (!track) return null;

  const starts = video.chapters.map((c) => c.start[track.language] ?? 0);
  const current = starts.reduce((at, s, i) => (now >= s ? i : at), 0);

  function switchTo(next: string) {
    if (next === lang) return;
    const chapter = video.chapters[current];
    resume.current = chapter ? (chapter.start[next] ?? 0) : 0;
    setLang(next);
    const url = new URL(window.location.href);
    url.searchParams.set("lang", next);
    window.history.replaceState(null, "", url);
  }

  function seek(seconds: number) {
    const v = el.current;
    if (!v) return;
    v.currentTime = seconds;
    void v.play().catch(() => undefined);
  }

  return (
    <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
      <div className="flex min-w-0 flex-1 flex-col gap-4">
        <div className="mos-frame">
          <video
            key={track.language}
            ref={el}
            controls
            playsInline
            preload="metadata"
            crossOrigin="anonymous"
            poster={video.summary.poster_url ?? undefined}
            controlsList="nodownload"
            aria-label={said(video.summary.title, track.language)}
            onLoadedMetadata={(event) => {
              if (resume.current !== null) {
                event.currentTarget.currentTime = resume.current;
                resume.current = null;
                void event.currentTarget.play().catch(() => undefined);
              }
            }}
            onTimeUpdate={(event) => setNow(event.currentTarget.currentTime)}
          >
            <source src={track.video_url} type="video/mp4" />
            <track kind="subtitles" src={track.captions_url} srcLang={track.language} label={track.name} />
            <track kind="chapters" src={track.chapters_url} srcLang={track.language} label={track.name} />
          </video>
        </div>
        {video.tracks.length > 1 && (
          <Segmented
            name="language"
            legend="Language"
            value={track.language}
            onValueChange={(value, checked) => checked && switchTo(value)}
            options={video.tracks.map((t) => ({ value: t.language, label: t.name }))}
          />
        )}
      </div>
      {video.chapters.length > 0 && (
        <nav aria-label="Chapters" className="lg:w-72">
          <h2 className="mb-2 font-medium">Chapters</h2>
          <ol className="mos-chapters">
            {video.chapters.map((c, i) => (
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
