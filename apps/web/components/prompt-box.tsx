"use client";

import { Input, Label, Textarea } from "@mos/ui";
import { Sparkles, Undo2 } from "lucide-react";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { refineAsk, refineCheck, refineReady } from "@/app/o/[org]/b/[brand]/refine-actions";
import {
  MAX_REFINE,
  REFINE_GIVE_UP_MS,
  REFINE_POLL_MS,
  type PromptPurpose,
  linksIn,
  refinable,
} from "@/lib/prompt-box";

import { staleMessage } from "@/lib/recovery";

// One look per business and brand per page, however many text boxes it has.
const readiness = new Map<string, Promise<boolean>>();

function ready(org: string, brand: string): Promise<boolean> {
  const key = `${org}/${brand}`;
  let found = readiness.get(key);
  if (!found) {
    found = refineReady(org, brand).catch(() => false);
    readiness.set(key, found);
  }
  return found;
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * A text box whose words go to the AI, with Refine (owner, 2026-12-22): the prompt writer turns
 * the person's words into a clear instruction for a picture, a video or a post. The answer
 * replaces the words in the box, with what was made clearer and Undo; nothing is made or sent
 * until the person sends the form. Refine shows only once the writer is switched on, on a
 * brand's pages (it reads the business and brand from the address).
 */
export function PromptBox({
  purpose,
  id,
  name,
  label,
  hint,
  maxLength = 2000,
  rows = 3,
  required,
  defaultValue = "",
  placeholder,
  minLength,
  value: controlled,
  onChange,
  links = [],
  pictures = 0,
  videos = 0,
  singleLine = false,
  hideLabel = false,
}: {
  purpose: PromptPurpose;
  id: string;
  name?: string;
  label: string;
  hint?: string;
  maxLength?: number;
  rows?: number;
  required?: boolean;
  defaultValue?: string;
  placeholder?: string;
  minLength?: number;
  /** Given with onChange when the page keeps the words itself. */
  value?: string;
  onChange?: (value: string) => void;
  /** What else the box knows, for the prompt writer: links and how many files were added. */
  links?: string[];
  pictures?: number;
  videos?: number;
  /** A one-line box (an Input) instead of a text area. */
  singleLine?: boolean;
  /** The label is read by screen readers only (the box sits under a heading that says it). */
  hideLabel?: boolean;
}) {
  // The business and brand come from the page's address (/o/<org>/b/<brand>/...).
  const params = useParams<{ org?: string; brand?: string }>();
  const org = params?.org ?? "";
  const brand = params?.brand ?? "";
  const [own, setOwn] = useState(defaultValue);
  const words = controlled ?? own;
  const set = (v: string) => {
    if (controlled === undefined) setOwn(v);
    onChange?.(v);
  };
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [before, setBefore] = useState<string | null>(null);
  const live = useRef(true);

  useEffect(() => {
    live.current = true;
    if (org && brand) void ready(org, brand).then((r) => live.current && setOn(r));
    return () => {
      live.current = false;
    };
  }, [org, brand]);

  async function refine() {
    setBusy(true);
    setError(null);
    setSaid(null);
    const mine = words;
    try {
      let step = await refineAsk(org, brand, {
        purpose,
        text: mine,
        links: [...new Set([...links, ...linksIn(mine)])],
        pictures,
        videos,
        maxLength: Math.min(maxLength, MAX_REFINE),
      });
      const until = Date.now() + REFINE_GIVE_UP_MS;
      while (step.state === "working" && Date.now() < until) {
        await wait(REFINE_POLL_MS);
        if (!live.current) return;
        step = await refineCheck(org, brand, step.id);
      }
      if (!live.current) return;
      if (step.state === "done") {
        setBefore(mine);
        set(step.prompt.slice(0, maxLength));
        setSaid(step.said);
      } else if (step.state === "failed") {
        setError(step.error);
      } else {
        setError("Your AI team is taking longer than usual. Try Refine again in a minute.");
      }
    } catch (error) {
      // A page from before an app update: a reload would lose the words, so it is only said.
      if (live.current) setError(staleMessage(error, false) ?? "That did not work. Try again.");
    } finally {
      if (live.current) setBusy(false);
    }
  }

  function undo() {
    if (before === null) return;
    set(before);
    setBefore(null);
    setSaid(null);
  }

  const described = [hint ? `${id}-hint` : null, said || error ? `${id}-refined` : null].filter(Boolean).join(" ");
  const common = {
    id,
    name,
    value: words,
    onChange: (e: { target: { value: string } }) => set(e.target.value),
    maxLength,
    minLength,
    required,
    placeholder,
    "aria-describedby": described || undefined,
    "aria-busy": busy || undefined,
  };

  return (
    <div className="mos-prompt" data-busy={busy ? "true" : undefined}>
      <div className="mos-prompt-head">
        <Label htmlFor={id} className={hideLabel ? "sr-only" : undefined}>
          {label}
        </Label>
        {on ? (
          <button
            type="button"
            className="mos-prompt-refine"
            onClick={() => void refine()}
            disabled={busy || !refinable(words) || words.length > MAX_REFINE}
            title={
              words.length > MAX_REFINE
                ? `Refine reads up to ${MAX_REFINE} characters`
                : refinable(words)
                  ? "Turn your words into a clear instruction for the AI"
                  : "Write a few words first"
            }
          >
            <Sparkles size={14} aria-hidden="true" />
            {busy ? "Refining…" : "Refine"}
          </button>
        ) : null}
      </div>
      {singleLine ? <Input {...common} /> : <Textarea {...common} rows={rows} />}
      {said || error ? (
        <p id={`${id}-refined`} className="mos-prompt-said" role="status" data-tone={error ? "error" : "done"}>
          <span>{error ?? `Refined by your AI team. ${said}`}</span>
          {before !== null && !error ? (
            <button type="button" className="mos-prompt-undo" onClick={undo}>
              <Undo2 size={13} aria-hidden="true" />
              Undo
            </button>
          ) : null}
        </p>
      ) : null}
      {hint ? (
        <p id={`${id}-hint`} className="text-[0.8125rem] text-fg-muted">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
