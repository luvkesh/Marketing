"use client";

import { Button, Field, InlineAlert, Input, Segmented, Select } from "@mos/ui";
import { Film } from "lucide-react";
import { useRouter } from "next/navigation";
import { type CSSProperties, useActionState, useState } from "react";

import { type ClipOptions, clock, creditsFor, LANGUAGE_LABEL, size } from "@/lib/clip-mine";
import { pressedEarly } from "@/lib/pressed-early";
import { useHydrated } from "@/lib/use-hydrated";

import type { ClipChoices, ClipTicket } from "@/app/o/[org]/b/[brand]/clips/actions";

interface Actions {
  start: (choices: ClipChoices) => Promise<ClipTicket>;
  uploaded: (sourceId: string) => Promise<string | null>;
}

/** Reads a chosen file's length in the browser, before anything is sent. */
function lengthOf(file: File): Promise<number | null> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const video = document.createElement("video");
    video.preload = "metadata";
    const done = (value: number | null) => {
      URL.revokeObjectURL(url);
      resolve(value);
    };
    video.onloadedmetadata = () => done(Number.isFinite(video.duration) ? video.duration : null);
    video.onerror = () => done(null);
    video.src = url;
  });
}

/** Sends the file with the presigned POST, telling how far it got (fetch cannot). */
function send(url: string, fields: Record<string, string>, file: File, onShare: (share: number) => void): Promise<boolean> {
  return new Promise((resolve) => {
    const body = new FormData();
    for (const [k, v] of Object.entries(fields)) body.append(k, v);
    body.append("file", file);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onShare(e.loaded / e.total);
    };
    xhr.onload = () => resolve(xhr.status >= 200 && xhr.status < 300);
    xhr.onerror = () => resolve(false);
    xhr.send(body);
  });
}

/**
 * The long video goes straight to storage (up to 2 GB) with the person's tick that the
 * business may cut it; then the page of that video follows the run.
 */
export function ClipUpload({ options, actions, sourceHref }: { options: ClipOptions; actions: Actions; sourceHref: string }) {
  const router = useRouter();
  const hydrated = useHydrated();
  const [early, earlyAction] = useActionState(pressedEarly, null);
  const [file, setFile] = useState<File | null>(null);
  const [seconds, setSeconds] = useState<number | null>(null);
  const [count, setCount] = useState(options.default_count);
  const [share, setShare] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function choose(chosen: File | null) {
    setError(null);
    setFile(chosen);
    setSeconds(null);
    if (chosen) setSeconds(await lengthOf(chosen));
  }

  async function submit(form: HTMLFormElement) {
    const data = new FormData(form);
    if (!file) return setError("Choose the video.");
    if (file.type && file.type !== "video/mp4") return setError("Use an MP4 video. Export it as MP4 and choose it again.");
    if (file.size > options.max_bytes) return setError(`The video is larger than ${size(options.max_bytes)}.`);
    if (seconds != null && seconds < options.min_seconds) return setError("The video is shorter than 30 seconds: there is nothing to cut from it.");
    if (seconds != null && seconds > options.max_seconds) return setError("The video is longer than three hours. Upload a shorter part.");
    if (data.get("rights") !== "on") return setError("Tick that your business may use this video.");
    setError(null);
    setShare(0);
    try {
      const length = String(data.get("clip_length") ?? "medium");
      const ticket = await actions.start({
        title: (String(data.get("title") ?? "").trim() || file.name.replace(/\.mp4$/i, "")).slice(0, 200),
        filename: file.name.slice(0, 255),
        size: file.size,
        rights: true,
        language: String(data.get("language") ?? "auto"),
        clipLength: length === "short" || length === "long" ? length : "medium",
        clipCount: count,
        frame: data.get("frame") === "fit" ? "fit" : "fill",
        captions: data.get("captions") === "on",
      });
      if (!ticket.ok) return setError(ticket.error);
      const sent = await send(ticket.url, ticket.fields, file, setShare);
      if (!sent) return setError("The video could not be sent to storage. Try again.");
      const problem = await actions.uploaded(ticket.sourceId);
      if (problem) return setError(problem);
      router.push(`${sourceHref}/${ticket.sourceId}`);
    } catch {
      setError("We could not reach the server. Try again in a moment.");
    } finally {
      setShare(null);
    }
  }

  const minutes = seconds != null ? Math.ceil(seconds / 60) : null;
  const busy = share != null;
  return (
    <form
      className="flex flex-col gap-5"
      action={earlyAction}
      onSubmit={(e) => {
        e.preventDefault();
        void submit(e.currentTarget);
      }}
    >
      {error ? <InlineAlert tone="danger" title={error} /> : null}
      {early && !error ? <InlineAlert tone="warning" title={early} /> : null}
      <label className="mos-video-drop" data-chosen={file ? "" : undefined}>
        <input
          type="file"
          name="file"
          accept="video/mp4"
          aria-label="Your long video"
          disabled={busy}
          onChange={(e) => void choose(e.currentTarget.files?.[0] ?? null)}
        />
        <Film className="size-8 text-accent" aria-hidden="true" />
        {file ? (
          <>
            <span className="font-semibold">{file.name}</span>
            <span className="text-[0.8125rem] text-fg-muted">
              {size(file.size)}
              {seconds != null ? ` · ${clock(seconds * 1000)} long` : ""}
            </span>
          </>
        ) : (
          <>
            <span className="font-semibold">Drop your long video here, or choose it</span>
            <span className="text-[0.8125rem] text-fg-muted">
              A talk, a podcast or a webinar. MP4, from 30 seconds to 3 hours, up to {size(options.max_bytes)}.
            </span>
          </>
        )}
      </label>

      <div className="grid gap-5 md:grid-cols-2">
        <Field id="clip-title" label="Name (optional)">
          <Input id="clip-title" name="title" maxLength={200} placeholder={file ? file.name.replace(/\.mp4$/i, "") : "Monsoon webinar"} />
        </Field>
        <Field id="clip-language" label="Language spoken">
          <Select id="clip-language" name="language" defaultValue="auto">
            {options.languages.map((l) => (
              <option key={l} value={l}>
                {LANGUAGE_LABEL[l] ?? l}
              </option>
            ))}
          </Select>
        </Field>
        <Segmented
          name="clip_length"
          legend="Clip length"
          defaultValue="medium"
          options={options.lengths.map((l) => ({ value: l.id, label: `${l.label} · ${l.min_seconds}–${l.max_seconds} s` }))}
        />
        <Segmented
          name="frame"
          legend="Fit to the phone screen"
          defaultValue="fill"
          options={[
            { value: "fill", label: "Fill the screen" },
            { value: "fit", label: "Whole picture" },
          ]}
        />
        <div className="flex flex-col gap-2">
          <label htmlFor="clip-count" className="text-[0.8125rem] font-medium">
            Up to {count} clip{count === 1 ? "" : "s"}
          </label>
          <input
            id="clip-count"
            type="range"
            min={1}
            max={options.max_count}
            value={count}
            onChange={(e) => setCount(Number(e.target.value))}
            className="mos-range max-w-sm"
            style={{ "--at": (count - 1) / Math.max(1, options.max_count - 1) } as CSSProperties}
          />
        </div>
        <label className="flex items-center gap-2 self-end text-[0.875rem]">
          <input type="checkbox" name="captions" defaultChecked />
          Captions on every clip, word by word
        </label>
      </div>

      <label className="flex items-start gap-2 text-[0.875rem]">
        <input type="checkbox" name="rights" className="mt-1" required />
        <span>
          {options.rights_text}
          <span className="block text-[0.8125rem] text-fg-muted">
            Only use videos your business made or has the right to use. Your tick is saved with the video and its clips.
          </span>
        </span>
      </label>

      {busy ? (
        <div className="flex flex-col gap-2" aria-live="polite">
          <div className="mos-meter" style={{ "--at": share } as CSSProperties} role="img" aria-label={`Sent ${Math.round(share * 100)}%`} />
          <span className="text-[0.8125rem] text-fg-muted">Sending the video… {Math.round(share * 100)}%</span>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-4">
        <Button type="submit" disabled={!hydrated || busy} aria-busy={!hydrated || busy}>
          {busy ? "Sending…" : "Find my clips"}
        </Button>
        <span className="text-[0.8125rem] text-fg-muted">
          {minutes != null
            ? `Up to ${creditsFor(minutes, count, options).toLocaleString("en-IN")} credits: ${options.credits_per_minute} a minute heard, ${options.credits_per_clip} a clip made.`
            : `${options.credits_per_minute} credits a minute heard, ${options.credits_per_clip} a clip made. You pay only for clips that are made.`}
        </span>
      </div>
    </form>
  );
}
