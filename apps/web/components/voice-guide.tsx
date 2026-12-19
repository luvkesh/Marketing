"use client";

import { Button, Tooltip, TooltipContent, TooltipTrigger } from "@mos/ui";
import { RotateCcw, Volume2, VolumeX } from "lucide-react";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useSyncExternalStore } from "react";

import { guideFor, pickVoice, serverSnapshot, setVoiceGuide, subscribe, voiceSnapshot } from "@/lib/voice-guide";

const noSubscribe = () => () => {};
const canSpeak = () => "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";
const cannotSpeak = () => false;

function speak(text: string): void {
  const synth = window.speechSynthesis;
  synth.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  const lang = document.documentElement.lang === "en" ? "en-IN" : document.documentElement.lang || "en-IN";
  utterance.lang = lang;
  const voice = pickVoice(synth.getVoices(), lang);
  if (voice) utterance.voice = voice;
  synth.speak(utterance);
}

/**
 * The top bar's voice guide switch (lib/voice-guide.ts). When on, the page's guide is read
 * aloud on arrival and again on request; turning it off stops speech at once. Browsers
 * without speech show the switch disabled, with the reason.
 */
export function VoiceGuide({ base }: { base: string }) {
  const pathname = usePathname();
  const on = useSyncExternalStore(subscribe, voiceSnapshot, serverSnapshot) === "1";
  const supported = useSyncExternalStore(noSubscribe, canSpeak, cannotSpeak);

  const play = useCallback(() => speak(guideFor(pathname, base)), [pathname, base]);

  // Speak on arrival at each page while the guide is on. Some browsers keep speech for
  // after the person's first click or key press on a freshly loaded page.
  useEffect(() => {
    if (!on || !supported) return;
    play();
    return () => window.speechSynthesis.cancel();
  }, [on, supported, play]);

  const toggle = () => {
    if (on && supported) window.speechSynthesis.cancel();
    setVoiceGuide(!on);
  };

  const reason = "This browser cannot speak, so the voice guide is unavailable";

  return (
    <div className="flex items-center">
      {on && supported ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <Button type="button" variant="ghost" size="icon-sm" aria-label="Hear this page's guide again" onClick={play}>
              <RotateCcw aria-hidden="true" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>Hear this page&apos;s guide again</TooltipContent>
        </Tooltip>
      ) : null}
      <Tooltip>
        <TooltipTrigger asChild>
          <span tabIndex={supported ? undefined : 0}>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={supported ? "Voice guide" : reason}
              aria-pressed={supported ? on : undefined}
              disabled={!supported}
              onClick={toggle}
            >
              {on && supported ? <Volume2 aria-hidden="true" /> : <VolumeX aria-hidden="true" />}
            </Button>
          </span>
        </TooltipTrigger>
        <TooltipContent>{supported ? (on ? "Voice guide is on" : "Voice guide is off") : reason}</TooltipContent>
      </Tooltip>
    </div>
  );
}
