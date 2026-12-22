"use client";

import { Button, InlineAlert } from "@mos/ui";
import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";

/**
 * Copies words to the clipboard and says so. The words stay readable beside it, so when the
 * browser refuses (an old browser, a page not served over HTTPS) the person can still select
 * them; `failed` tells them to.
 */
export function CopyButton({
  text,
  label,
  copied,
  failed,
}: {
  text: string;
  label: string;
  copied: string;
  failed: string;
}) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");

  useEffect(() => {
    if (state !== "copied") return;
    const back = window.setTimeout(() => setState("idle"), 2500);
    return () => window.clearTimeout(back);
  }, [state]);

  function copy() {
    const clipboard = typeof navigator === "undefined" ? undefined : navigator.clipboard;
    if (!clipboard) {
      setState("failed");
      return;
    }
    void clipboard
      .writeText(text)
      .then(() => setState("copied"))
      .catch(() => setState("failed"));
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-3">
      <Button type="button" variant="secondary" onClick={copy}>
        {state === "copied" ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
        <span aria-live="polite">{state === "copied" ? copied : label}</span>
      </Button>
      {state === "failed" && <InlineAlert compact tone="warning" title={failed} />}
    </span>
  );
}
