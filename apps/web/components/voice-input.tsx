"use client";

import { Button } from "@mos/ui";
import { Mic, Square } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

/**
 * Talk instead of typing (owner, 2026-12-29: "Yes!! But it should be fast!"). The browser's own
 * speech recognition (Web Speech API) turns speech into text as the person speaks: the words
 * appear in the box at once, and when they stop talking the message is sent. Nothing is
 * recorded or kept by the app; the browser sends the sound to its own speech service (Google in
 * Chrome and Edge, Apple in Safari) and gives back text. Browsers without it (Firefox) show no
 * microphone. Sending only asks: Chief Mo still acts only on a Confirm.
 */

interface Alternative {
  readonly transcript: string;
}
interface Result {
  readonly isFinal: boolean;
  readonly length: number;
  readonly [index: number]: Alternative;
}
interface ResultEvent {
  readonly resultIndex: number;
  readonly results: { readonly length: number; readonly [index: number]: Result };
}
interface ErrorEvent {
  readonly error: string;
}
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: ResultEvent) => void) | null;
  onerror: ((event: ErrorEvent) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionClass = new () => Recognition;

function recognitionClass(): RecognitionClass | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionClass; webkitSpeechRecognition?: RecognitionClass };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

const noSubscription = () => () => {};

/** Why listening stopped, in plain words (the API's error codes). */
export function micProblem(code: string): string | null {
  if (code === "aborted" || code === "no-speech") return null;
  if (code === "not-allowed" || code === "service-not-allowed")
    return "The browser is not letting this page use the microphone. Allow it in the address bar, then try again.";
  if (code === "audio-capture") return "No microphone was found.";
  if (code === "network") return "Speech to text needs the internet. Please try again, or type instead.";
  return "That did not work. Please try again, or type instead.";
}

export function VoiceInput({
  lang,
  disabled,
  onText,
  onDone,
  onProblem,
}: {
  /** The language to listen for, such as en-IN or hi-IN. */
  lang: string;
  disabled: boolean;
  /** The words so far, while the person speaks. */
  onText: (text: string) => void;
  /** They stopped talking: the final words (empty when nothing was heard). */
  onDone: (text: string) => void;
  onProblem: (message: string | null) => void;
}) {
  const supported = useSyncExternalStore(
    noSubscription,
    () => recognitionClass() !== null,
    () => false,
  );
  const [listening, setListening] = useState(false);
  const live = useRef<Recognition | null>(null);
  const heard = useRef("");

  useEffect(() => () => live.current?.abort(), []);

  if (!supported) return null;

  const start = () => {
    const Klass = recognitionClass();
    if (!Klass) return;
    const r = new Klass();
    r.lang = lang;
    // One request at a time, with the words shown as they come: the fastest way to a message.
    r.continuous = false;
    r.interimResults = true;
    heard.current = "";
    r.onresult = (event) => {
      let text = "";
      for (let i = 0; i < event.results.length; i++) text += event.results[i]?.[0]?.transcript ?? "";
      heard.current = text.trim();
      onText(heard.current);
    };
    r.onerror = (event) => onProblem(micProblem(event.error));
    r.onend = () => {
      setListening(false);
      live.current = null;
      onDone(heard.current);
    };
    onProblem(null);
    live.current = r;
    setListening(true);
    try {
      r.start();
    } catch {
      setListening(false);
      live.current = null;
    }
  };

  return (
    <Button
      type="button"
      size="icon-sm"
      variant={listening ? "secondary" : "ghost"}
      aria-label={listening ? "Stop listening" : "Speak instead of typing"}
      aria-pressed={listening}
      disabled={disabled && !listening}
      onClick={() => (listening ? live.current?.stop() : start())}
    >
      {listening ? <Square aria-hidden="true" /> : <Mic aria-hidden="true" />}
    </Button>
  );
}
