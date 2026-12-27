"use client";

import { Button, Tooltip, TooltipContent, TooltipTrigger } from "@mos/ui";
import { RotateCcw, Volume2, VolumeX } from "lucide-react";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useSyncExternalStore } from "react";

import { guideAudio, guideKeyFor, serverSnapshot, setVoiceGuide, subscribe, voiceSnapshot } from "@/lib/voice-guide";

/**
 * The top bar's voice guide switch (lib/voice-guide.ts). When on, the page's guide recording
 * plays on arrival and again on request; turning it off stops it at once. Nothing is fetched
 * while the guide is off.
 */
export function VoiceGuide({
  base,
  labels,
}: {
  base: string;
  /** The switch's words in the person's language. */
  labels: { label: string; on: string; off: string; again: string };
}) {
  const pathname = usePathname();
  const on = useSyncExternalStore(subscribe, voiceSnapshot, serverSnapshot) === "1";
  // One element for every page, so a browser that allowed it once keeps allowing it.
  const audio = useRef<HTMLAudioElement | null>(null);

  const play = useCallback(() => {
    const el = (audio.current ??= new Audio());
    el.src = guideAudio(guideKeyFor(pathname, base));
    // A browser may hold sound back until the person's first click on a freshly loaded
    // page; "Hear this page's guide again" then plays it.
    el.play().catch(() => undefined);
  }, [pathname, base]);

  useEffect(() => {
    if (!on) return;
    play();
    return () => audio.current?.pause();
  }, [on, play]);

  const toggle = () => {
    if (on) audio.current?.pause();
    setVoiceGuide(!on);
  };

  return (
    <div className="flex items-center">
      {on ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <Button type="button" variant="ghost" size="icon-sm" aria-label={labels.again} onClick={play}>
              <RotateCcw aria-hidden="true" />
            </Button>
          </TooltipTrigger>
          <TooltipContent>{labels.again}</TooltipContent>
        </Tooltip>
      ) : null}
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={labels.label}
            aria-pressed={on}
            onClick={toggle}
          >
            {on ? <Volume2 aria-hidden="true" /> : <VolumeX aria-hidden="true" />}
          </Button>
        </TooltipTrigger>
        <TooltipContent>{on ? labels.on : labels.off}</TooltipContent>
      </Tooltip>
    </div>
  );
}
