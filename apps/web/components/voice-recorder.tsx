"use client";

import { Button, InlineAlert } from "@mos/ui";
import { useEffect, useRef, useState } from "react";

import { IN_PROGRESS, UPLOAD_UNREACHABLE } from "@/lib/assets";
import { useHydrated } from "@/lib/use-hydrated";
import { encodeWav, lengthWords, WAV_RATE } from "@/lib/wav";

type Step = "idle" | "recording" | "sending" | "checking" | "kept";

interface Actions {
  start: (size: number) => Promise<{ ok: true; versionId: string; url: string; fields: Record<string, string> } | { ok: false; error: string }>;
  complete: (versionId: string) => Promise<string | null>;
  status: (versionId: string) => Promise<string>;
  cancel: (versionId: string) => Promise<void>;
}

/** The recording as one channel at the WAV rate, whatever the browser recorded it in. */
async function toWav(blob: Blob): Promise<{ wav: Uint8Array; seconds: number }> {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const frames = Math.max(1, Math.ceil(decoded.duration * WAV_RATE));
    const offline = new OfflineAudioContext(1, frames, WAV_RATE);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const mono = await offline.startRendering();
    return { wav: encodeWav(mono.getChannelData(0)), seconds: decoded.duration };
  } finally {
    void context.close();
  }
}

/**
 * Records the member reading the consent and then speaking for a minute or two, turns it
 * into a WAV, uploads it to the brand's storage and waits for the checks. The kept version
 * goes with the form as ``recording_version_id``.
 */
export function VoiceRecorder({ actions, minSeconds, maxSeconds }: { actions: Actions; minSeconds: number; maxSeconds: number }) {
  const hydrated = useHydrated();
  const [step, setStep] = useState<Step>("idle");
  const [error, setError] = useState<string | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [kept, setKept] = useState<string | null>(null);
  const [listen, setListen] = useState<string | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const started = useRef(0);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(
    () => () => {
      if (timer.current) clearInterval(timer.current);
      recorder.current?.stream.getTracks().forEach((t) => t.stop());
    },
    [],
  );
  useEffect(() => () => (listen ? URL.revokeObjectURL(listen) : undefined), [listen]);

  async function begin() {
    setError(null);
    setKept(null);
    setListen(null);
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: false } });
    } catch {
      return setError("The microphone could not be used. Allow it for this site in your browser, then try again.");
    }
    const made = new MediaRecorder(stream);
    chunks.current = [];
    made.ondataavailable = (e) => {
      if (e.data.size > 0) chunks.current.push(e.data);
    };
    made.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      void finish(new Blob(chunks.current, { type: made.mimeType }));
    };
    recorder.current = made;
    started.current = Date.now();
    setSeconds(0);
    timer.current = setInterval(() => {
      const now = (Date.now() - started.current) / 1000;
      setSeconds(now);
      if (now >= maxSeconds) stop();
    }, 250);
    made.start(1000);
    setStep("recording");
  }

  function stop() {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    if (recorder.current?.state === "recording") recorder.current.stop();
  }

  async function finish(blob: Blob) {
    let waiting: string | null = null;
    let decoded: Awaited<ReturnType<typeof toWav>>;
    try {
      decoded = await toWav(blob);
    } catch {
      // A recording stopped at once holds no sound the browser can read: say so, not
      // that the server is out of reach (nothing was sent yet).
      setStep("idle");
      const spoken = (Date.now() - started.current) / 1000;
      return setError(
        spoken < minSeconds
          ? `That was ${lengthWords(spoken)}. Keep talking for at least ${lengthWords(minSeconds)}, a minute or two is best.`
          : "The recording could not be read. Record it again.",
      );
    }
    try {
      const { wav, seconds: length } = decoded;
      if (length < minSeconds) {
        setStep("idle");
        return setError(`That was ${lengthWords(length)}. Keep talking for at least ${lengthWords(minSeconds)}, a minute or two is best.`);
      }
      const file = new Blob([wav.buffer as ArrayBuffer], { type: "audio/wav" });
      setListen(URL.createObjectURL(file));
      setStep("sending");
      const ticket = await actions.start(file.size);
      if (!ticket.ok) {
        setStep("idle");
        return setError(ticket.error);
      }
      waiting = ticket.versionId;
      const body = new FormData();
      for (const [k, v] of Object.entries(ticket.fields)) body.append(k, v);
      body.append("file", file, "my-voice.wav");
      const sent = await fetch(ticket.url, { method: "POST", body }).catch(() => null);
      if (!sent?.ok) {
        await actions.cancel(ticket.versionId).catch(() => undefined);
        setStep("idle");
        return setError("The recording could not be sent. Try again.");
      }
      const problem = await actions.complete(ticket.versionId);
      if (problem) {
        await actions.cancel(ticket.versionId).catch(() => undefined);
        setStep("idle");
        return setError(problem);
      }
      waiting = null;
      setStep("checking");
      let status = "verifying";
      for (let i = 0; i < 60 && IN_PROGRESS.has(status); i++) {
        await new Promise((r) => setTimeout(r, i < 5 ? 500 : 2000));
        status = await actions.status(ticket.versionId);
      }
      if (status !== "stored") {
        setStep("idle");
        return setError("The recording did not pass the checks. Record it again.");
      }
      setKept(ticket.versionId);
      setStep("kept");
    } catch {
      if (waiting) void actions.cancel(waiting).catch(() => undefined);
      setStep("idle");
      setError(UPLOAD_UNREACHABLE);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {kept ? <input type="hidden" name="recording_version_id" value={kept} /> : null}
      {error ? <InlineAlert tone="danger" title={error} /> : null}
      {step === "kept" ? <InlineAlert tone="success" title="Your recording is kept and checked." /> : null}
      <div className="flex flex-wrap items-center gap-3">
        {step === "recording" ? (
          <Button type="button" variant="danger" onClick={stop}>
            Stop recording
          </Button>
        ) : (
          <Button
            type="button"
            variant={kept ? "secondary" : "primary"}
            disabled={!hydrated || step === "sending" || step === "checking"}
            aria-busy={step === "sending" || step === "checking"}
            onClick={() => void begin()}
          >
            {step === "sending" ? "Sending…" : step === "checking" ? "Checking…" : kept ? "Record again" : "Start recording"}
          </Button>
        )}
        <span className="text-[0.8125rem] text-fg-muted" aria-live="polite">
          {step === "recording"
            ? `Recording ${lengthWords(seconds)} of up to ${lengthWords(maxSeconds)}`
            : `At least ${lengthWords(minSeconds)}; a minute or two in a quiet room is best.`}
        </span>
      </div>
      {listen && step !== "recording" ? (
        // A recording the person just made: there is nothing to caption.
        <audio controls src={listen} className="w-full" aria-label="Listen to your recording" />
      ) : null}
    </div>
  );
}
