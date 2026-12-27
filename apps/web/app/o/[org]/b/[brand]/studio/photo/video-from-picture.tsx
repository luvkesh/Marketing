"use client";

import { Button, InlineAlert } from "@mos/ui";
import { Clapperboard } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { formatNanos } from "@/lib/costs";
import { NOT_REACHED, staleMessage } from "@/lib/recovery";

import type { VideoResult } from "./actions";

export type MakeVideo = (request: { versionId: string; about: string; costNanos: number }) => Promise<VideoResult>;

/**
 * Under one studio picture: a short upright video that starts from it. The price is shown
 * first and nothing is asked for until the person presses the button that names it.
 */
export function VideoFromPicture({
  versionId,
  about,
  costNanos,
  seconds,
  currency,
  assetsBase,
  make,
}: {
  versionId: string;
  about: string;
  costNanos: number;
  seconds: number;
  currency: string;
  assetsBase: string;
  make: MakeVideo;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<VideoResult | null>(null);
  const price = formatNanos(costNanos, currency);

  if (done?.ok) {
    return (
      <InlineAlert tone="success" title={done.reused ? "This video was already asked for" : "Video started"}>
        {done.reused ? "It was not charged again. " : "It takes a few minutes and is charged only once it is made. "}
        <Link className="text-accent hover:underline" href={assetsBase}>
          See it in your Media library
        </Link>
      </InlineAlert>
    );
  }
  if (!open) {
    return (
      <div>
        <Button type="button" variant="secondary" size="sm" className="rounded-full" onClick={() => setOpen(true)}>
          <Clapperboard aria-hidden="true" className="mr-1.5 size-3.5" />
          Make a short video
        </Button>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-3 border-t border-border pt-3" data-testid="video-from-picture">
      <p className="text-[0.8125rem] text-fg-muted">
        A {seconds} second upright video (9:16) that starts from this picture, with a slow camera move. It costs{" "}
        {price}, charged only once it is made, and counts toward your AI spending limit. A video is drawn by AI, so
        look at it before you post it.
      </p>
      {done && !done.ok ? (
        <InlineAlert tone="warning" title="The video was not started">
          {done.error}
        </InlineAlert>
      ) : null}
      <div>
        <Button
          type="button"
          size="sm"
          className="rounded-full"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            void make({ versionId, about, costNanos })
              .then(setDone)
              .catch((error: unknown) => {
                // A page left open across an app update reloads into the new one; anything else is said.
                setDone({ ok: false, error: staleMessage(error) ?? NOT_REACHED });
              })
              .finally(() => setBusy(false));
          }}
        >
          {busy ? "Starting…" : `Make the video for ${price}`}
        </Button>
      </div>
    </div>
  );
}
