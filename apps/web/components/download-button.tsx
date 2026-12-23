"use client";

import { Button, InlineAlert } from "@mos/ui";
import { useState, useTransition } from "react";

import { callAction, NOT_REACHED } from "@/lib/recovery";

/**
 * Asks the server for a fresh download link, then opens it. The page stays as it was, so
 * the button is ready again for a second download without a reload.
 */
export function DownloadButton({
  getLink,
  label = "Download",
}: {
  getLink: () => Promise<{ url: string } | { error: string }>;
  label?: string;
}) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <Button
        type="button"
        variant="secondary"
        disabled={pending}
        onClick={() =>
          startTransition(async () => {
            setError(null);
            // A page left open across an app update reloads into the new one.
            const result = await callAction(getLink, setError).catch(() => ({ error: NOT_REACHED }));
            if (!result) return;
            if ("url" in result) window.location.assign(result.url);
            else setError(result.error);
          })
        }
      >
        {pending ? "Preparing…" : label}
      </Button>
      {error ? <InlineAlert compact tone="danger" title={error} /> : null}
    </div>
  );
}
