"use client";

import { Badge, Button, cn, Disclosure, FadeIn } from "@mos/ui";
import { ArrowRight, ArrowUp, CircleCheck, Crosshair, KeyRound, RotateCcw, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, useSyncExternalStore, type ReactNode } from "react";

import { confirmProposal, sendMessage } from "@/app/o/[org]/b/[brand]/ask/actions";
import {
  AI_NOT_SET_UP,
  announcement,
  type ConversationDetail,
  destinationLink,
  droppedSentence,
  failureSentence,
  finishedSince,
  isWaiting,
  leftOutNotices,
  MAX_TEXT,
  type Message,
  needsStepUp,
  permissionText,
  pollDelay,
  POLL,
  prefillLines,
  problemSentence,
  type Proposal,
  proposalState,
  proposalText,
  questionOf,
  resultLink,
  sourceLabels,
  STALLED_TEXT,
  STATE_LABEL,
  STATE_TONE,
  SETTING_ACTIONS,
  SUGGESTIONS,
  timeLeft,
} from "@/lib/assistant";
import { landOn } from "@/lib/land-on";

import { staleMessage } from "@/lib/recovery";
import type { ScreenItem, Seen } from "@/lib/screen";
import { VoiceInput } from "@/components/voice-input";
import { STEP_UP_CODE, stepUpHref } from "@/lib/step-up";

// The time, for how long a request can still be confirmed: one clock for every chat on the
// page, ticking while one is shown; null on the server, where the API decides.
let clock = 0;
const listeners = new Set<() => void>();
let ticking: number | undefined;
function subscribeClock(listener: () => void) {
  listeners.add(listener);
  clock = Date.now();
  ticking ??= window.setInterval(() => {
    clock = Date.now();
    for (const l of listeners) l();
  }, 15_000);
  return () => {
    listeners.delete(listener);
    if (!listeners.size && ticking !== undefined) {
      window.clearInterval(ticking);
      ticking = undefined;
    }
  };
}
/** Reads the time again at once, so a reply that just arrived shows its full time left. */
function tickClock() {
  if (ticking === undefined) return;
  clock = Date.now();
  for (const l of listeners) l();
}
const clockNow = () => (ticking === undefined ? null : clock);
const noClock = () => null;

// Phones and tablets: their keyboards have no Shift + Enter, so Enter adds a line there and
// the Send button sends. False on the server and before hydration (Enter sends).
function subscribeCoarse(listener: () => void) {
  const query = window.matchMedia("(pointer: coarse)");
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
}
const coarseNow = () => window.matchMedia("(pointer: coarse)").matches;
const notCoarse = () => false;

function readingMotion(): ScrollBehavior {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}

function Avatar() {
  return (
    <span
      aria-hidden="true"
      className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent-strong"
    >
      <Sparkles className="size-3.5" />
    </span>
  );
}

// Replies are tinted, not outlined: the chat panel is already the one box (no box inside a box).
const BUBBLE_TONE = {
  answered: "bg-fg/[0.05]",
  held: "bg-warning/10",
  failed: "bg-danger/10",
} as const;

/**
 * The chat with the assistant, shared by the panel (every brand page) and the Ask page. The
 * parent keeps the conversation (so the panel can close and open again); this sends, polls
 * while a reply is being written, and confirms requests, all as the signed-in person.
 */
export function AssistantChat({
  base,
  org,
  brand,
  page,
  conversation,
  onConversation,
  onNavigate,
  inputId,
  className,
  look,
  onPoint,
  notice,
}: {
  base: string;
  org: string;
  brand: string;
  /** The page the person is on, sent with each message. */
  page: string | null;
  conversation: ConversationDetail | null;
  onConversation: (next: ConversationDetail) => void;
  /** Called when the person follows a link from the chat (the panel closes). */
  onNavigate?: () => void;
  inputId?: string;
  className?: string;
  /** What the person sees, sent with each message (lib/screen.ts); the panel gives it. */
  look?: () => Seen;
  /** Points at an element of the page a reply names (the panel closes); the panel gives it. */
  onPoint?: (target: ScreenItem) => void;
  /** A sentence from the panel, such as "That is not on this page any more." */
  notice?: string | null;
}) {
  const ownId = useId();
  const fieldId = inputId ?? `${ownId}-message`;
  const hintId = `${ownId}-hint`;
  const now = useSyncExternalStore(subscribeClock, clockNow, noClock);
  const coarse = useSyncExternalStore(subscribeCoarse, coarseNow, notCoarse);
  const messages = conversation?.messages ?? [];
  const id = conversation?.id ?? null;
  const waiting = isWaiting(messages);
  // This deployment has no AI model: say so plainly instead of letting messages wait forever.
  const aiOff = conversation?.ai_ready === false;

  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  // The person's message, shown at once while it is on its way (taken back if it fails).
  const [outgoing, setOutgoing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Requests whose Confirm asked for the sign-in code first (a setting that gives the AI room).
  const [stepUps, setStepUps] = useState<ReadonlySet<string>>(new Set());
  const [said, setSaid] = useState("");
  const [stalled, setStalled] = useState(false);
  const [round, setRound] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [cardErrors, setCardErrors] = useState<Record<string, string>>({});
  const [notNow, setNotNow] = useState<ReadonlySet<string>>(() => new Set());
  // Another conversation (or a new one): its own state starts clean.
  const [showing, setShowing] = useState(id);
  if (showing !== id) {
    setShowing(id);
    setError(null);
    setStalled(false);
  }
  // Messages already shown when the chat opened appear at once; new ones and changes fade in.
  const [shown] = useState(() => new Set(messages.map((m) => `${m.id}:${m.status}`)));

  const input = useRef<HTMLTextAreaElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const latest = useRef(conversation);
  const notify = useRef(onConversation);
  useEffect(() => {
    latest.current = conversation;
    notify.current = onConversation;
  });

  /** Takes a newer copy of the conversation, announcing replies that finished. */
  const take = (next: ConversationDetail) => {
    const done = finishedSince(latest.current?.messages ?? [], next.messages).at(-1);
    if (done) setSaid(announcement(done));
    latest.current = next;
    notify.current(next);
    tickClock();
  };

  // While a reply is being written, ask for the conversation again, a little later each time.
  useEffect(() => {
    if (!id || !waiting) return;
    let attempt = 0;
    let timer = 0;
    let cancelled = false;
    const started = Date.now();
    // Past giveUpAfter it says so and keeps asking, slowly: the API fails a reply nobody took
    // up after STALE_MINUTES, and the next read shows that, so the chat never locks for good.
    let slow = false;
    const tick = async () => {
      if (cancelled) return;
      if (!slow && Date.now() - started > POLL.giveUpAfter) {
        slow = true;
        setStalled(true);
      }
      if (!document.hidden) {
        try {
          const response = await fetch(`${base}/ask/conversations/${id}`, { cache: "no-store" });
          if (cancelled) return;
          if (response.status === 401 || response.status === 404) {
            setError(problemSentence(response.status === 401 ? "signed_out" : "not_found"));
            return;
          }
          if (response.ok) {
            const next = (await response.json()) as ConversationDetail;
            if (cancelled) return;
            take(next);
            if (!isWaiting(next.messages)) return;
          }
        } catch {
          // A network blip: ask again at the next step.
        }
      }
      timer = window.setTimeout(tick, pollDelay(attempt++, slow));
    };
    timer = window.setTimeout(tick, pollDelay(attempt++));
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // The loop restarts for another conversation, a new wait, or "Check again".
  }, [base, id, waiting, round]);

  // Keep the newest message in view.
  const last = messages.at(-1);
  useEffect(() => {
    const box = scroller.current;
    if (box) box.scrollTo({ top: box.scrollHeight, behavior: readingMotion() });
  }, [messages.length, last?.status, outgoing]);

  const send = async (text: string, fromDraft: boolean) => {
    const body = text.trim();
    if (!body || sending || waiting || aiOff) return;
    if (body.length > MAX_TEXT) {
      setError(problemSentence("validation_failed"));
      return;
    }
    setSending(true);
    setError(null);
    setStalled(false);
    setOutgoing(body);
    if (fromDraft) setDraft("");
    setSaid("Sending…");
    // A message that did not go is put back in the box, unless something new was typed.
    const takeBack = () => {
      if (fromDraft) setDraft((typed) => (typed ? typed : text));
    };
    try {
      const result = await sendMessage(org, brand, id, body, page, look?.() ?? null);
      if (result.conversation) take(result.conversation);
      if (result.ok) {
        setSaid("Sent. The assistant is writing a reply.");
      } else {
        takeBack();
        setSaid("");
        setError(result.error);
      }
    } catch (error) {
      takeBack();
      setSaid("");
      // A page from before an app update: a reload would lose the message, so it is only said.
      setError(staleMessage(error, false) ?? "That did not reach the app. Check your connection and try again.");
    } finally {
      setOutgoing(null);
      setSending(false);
      input.current?.focus();
    }
  };

  const refresh = async (): Promise<ConversationDetail | null> => {
    if (!id) return null;
    try {
      const response = await fetch(`${base}/ask/conversations/${id}`, { cache: "no-store" });
      if (!response.ok) return null;
      const next = (await response.json()) as ConversationDetail;
      take(next);
      return next;
    } catch {
      // Left as shown; the next action reads it again.
      return null;
    }
  };

  const confirm = async (message: Message, proposal: Proposal) => {
    const key = `${message.id}:${proposal.index}`;
    setBusy(key);
    setCardErrors((errors) => {
      const next = { ...errors };
      delete next[key];
      return next;
    });
    try {
      const result = await confirmProposal(org, brand, message.id, proposal.index);
      const current = latest.current;
      if (result.ok) {
        if (current) {
          take({ ...current, messages: current.messages.map((m) => (m.id === message.id ? result.message : m)) });
        }
        const done = result.message.proposals.find((p) => p.index === proposal.index);
        setSaid(done?.status === "failed" ? `Not done. ${failureSentence(done)}` : (done?.result_text ?? "Done."));
      } else {
        setCardErrors((errors) => ({ ...errors, [key]: result.error }));
        if (result.code === STEP_UP_CODE) setStepUps((keys) => new Set(keys).add(key));
        if (result.code === "proposal_used") {
          // Answered in another window: once the card shows how it ended, that says it all.
          const next = await refresh();
          const after = next?.messages.find((m) => m.id === message.id)?.proposals.find((p) => p.index === proposal.index);
          if (after && after.status !== "proposed") {
            setCardErrors((errors) => {
              const rest = { ...errors };
              delete rest[key];
              return rest;
            });
          }
        }
      }
    } catch (error) {
      const text = staleMessage(error, false) ?? "That did not reach the app. Check your connection and try again.";
      setCardErrors((errors) => ({ ...errors, [key]: text }));
    } finally {
      setBusy(null);
    }
  };

  const follow = (link: { href: string; label: string }, text: ReactNode, variant: "secondary" | "link" = "secondary") => (
    <Button asChild variant={variant} size="sm" className={variant === "secondary" ? "gap-1.5" : undefined}>
      <Link href={link.href} onClick={onNavigate}>
        {text}
        {variant === "secondary" ? <ArrowRight aria-hidden="true" /> : null}
      </Link>
    </Button>
  );

  const renderProposal = (message: Message, proposal: Proposal) => {
    const key = `${message.id}:${proposal.index}`;
    const state = proposalState(proposal, now);
    const working = busy === key;
    const result = proposal.result ? resultLink(base, proposal.result) : null;
    const left = timeLeft(proposal, now);
    return (
      <article
        key={key}
        aria-label={`Request: ${proposalText(proposal)}`}
        className="border-l-2 border-accent/60 py-1 pl-3.5"
      >
        <p className="text-[0.75rem] font-medium text-fg-muted">
          {state === "confirmed"
            ? "Done"
            : state === "failed"
              ? "Not done"
              : state === "expired"
                ? "Expired"
                : "For you to confirm"}
        </p>
        <p className="mt-1 text-sm text-pretty">{proposalText(proposal)}</p>
        {state === "waiting" && SETTING_ACTIONS.has(proposal.action) ? (
          <p className="mt-1 flex gap-1.5 text-[0.75rem] text-fg-muted">
            <KeyRound aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
            If this gives the AI more room, it asks for your sign-in code first.
          </p>
        ) : null}
        {state === "waiting" && !notNow.has(key) ? (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button type="button" size="sm" disabled={working} onClick={() => void confirm(message, proposal)}>
              {working ? "Confirming…" : "Confirm"}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={working}
              onClick={() => setNotNow((keys) => new Set(keys).add(key))}
            >
              Not now
            </Button>
            {left ? <span className="text-[0.75rem] text-fg-muted">{left}</span> : null}
          </div>
        ) : null}
        {state === "waiting" && notNow.has(key) ? (
          <p className="mt-2 flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-muted">
            Nothing was done.
            <Button
              type="button"
              variant="link"
              size="sm"
              onClick={() =>
                setNotNow((keys) => {
                  const next = new Set(keys);
                  next.delete(key);
                  return next;
                })
              }
            >
              Show it again
            </Button>
          </p>
        ) : null}
        {state === "confirmed" ? (
          <div className="mt-2 flex flex-col items-start gap-2">
            <p className="flex gap-1.5 text-[0.8125rem] text-success">
              <CircleCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
              <span className="text-fg">{proposal.result_text ?? "Done."}</span>
            </p>
            {result ? follow(result, `See it on ${result.label}`) : null}
          </div>
        ) : null}
        {state === "failed" ? <p className="mt-2 text-[0.8125rem] text-danger">{failureSentence(proposal)}</p> : null}
        {state === "expired" ? (
          <p className="mt-2 text-[0.8125rem] text-fg-muted">This request expired. Ask again if you still want it.</p>
        ) : null}
        {cardErrors[key] ? (
          <p role="alert" className="mt-2 text-[0.8125rem] text-danger">
            {cardErrors[key]}
          </p>
        ) : null}
        {stepUps.has(key) && state === "waiting" ? (
          <div className="mt-2">
            {/* Back to this page with the panel open (#sheet=ask), where they press Confirm again. */}
            <Button asChild variant="secondary" size="sm" className="gap-1.5">
              <a href={stepUpHref(`${window.location.pathname}${window.location.search}#sheet=ask`, 300)}>
                <KeyRound aria-hidden="true" />
                Confirm it&apos;s you
              </a>
            </Button>
          </div>
        ) : null}
      </article>
    );
  };

  const renderReply = (message: Message, isLast: boolean) => {
    if (message.status === "pending") {
      return (
        <div className="flex items-start gap-2.5">
          <Avatar />
          <div className="flex flex-col items-start gap-2">
            <div className="flex items-center gap-2 rounded-lg rounded-tl-sm bg-fg/[0.05] px-3.5 py-2.5">
              <span aria-hidden="true" className="flex gap-1">
                {[0, 150, 300].map((delay) => (
                  <span
                    key={delay}
                    className="size-1.5 animate-pulse rounded-full bg-fg-muted"
                    style={{ animationDelay: `${delay}ms` }}
                  />
                ))}
              </span>
              <span className="text-[0.8125rem] text-fg-muted">{STATE_LABEL.pending}</span>
            </div>
            {stalled && isLast ? (
              <div className="flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-muted">
                {STALLED_TEXT}
                <Button
                  type="button"
                  variant="link"
                  size="sm"
                  onClick={() => {
                    setStalled(false);
                    setRound((r) => r + 1);
                  }}
                >
                  Check again
                </Button>
              </div>
            ) : null}
          </div>
        </div>
      );
    }
    const status = message.status === "held" || message.status === "failed" ? message.status : "answered";
    const destination = message.destination ? destinationLink(base, message.destination) : null;
    const stepUp = message.destination ? needsStepUp(message.destination) : false;
    const suggested = prefillLines(message.destination?.prefill ?? null);
    const question = status === "failed" && isLast ? questionOf(messages, message) : null;
    const leftOut = leftOutNotices(message);
    const details = message.source_refs.length > 0 || message.dropped.length > 0 || message.proposals.length > 0;
    return (
      <div className="flex items-start gap-2.5">
        <Avatar />
        <div className="flex min-w-0 flex-1 flex-col items-start gap-2.5">
          <div className={cn("max-w-full rounded-lg rounded-tl-sm px-3.5 py-2.5 text-sm", BUBBLE_TONE[status])}>
            {status !== "answered" ? (
              <div className="mb-1.5">
                <Badge tone={STATE_TONE[status]}>{STATE_LABEL[status]}</Badge>
              </div>
            ) : null}
            <p className="whitespace-pre-wrap text-pretty break-words">{message.text}</p>
            {leftOut.length ? (
              <ul aria-label="Not done" className="mt-2 space-y-1 border-t border-border pt-2 text-[0.8125rem] text-fg">
                {leftOut.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            ) : null}
          </div>
          {message.highlight && onPoint && isLast ? (
            <Button type="button" variant="secondary" size="sm" className="gap-1.5" onClick={() => onPoint(message.highlight as ScreenItem)}>
              <Crosshair aria-hidden="true" />
              Show me {message.highlight.text}
            </Button>
          ) : null}
          {destination && !stepUp ? follow(destination, `Go to ${destination.label}`) : null}
          {destination && stepUp ? (
            <div className="w-full border-l-2 border-border py-1 pl-3.5">
              <p className="flex gap-1.5 text-[0.8125rem]">
                <KeyRound aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-fg-muted" />
                This change needs a second sign-in step, so you make it on its own page.
              </p>
              <div className="mt-2.5 flex flex-col items-start gap-2">
                {follow(destination, `Open ${destination.label}`)}
                {suggested.length ? (
                  <Disclosure label="Show what was suggested" openLabel="Hide what was suggested">
                    <ul className="list-disc space-y-0.5 pl-5 text-[0.8125rem] text-fg-muted">
                      {suggested.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  </Disclosure>
                ) : null}
              </div>
            </div>
          ) : null}
          {message.proposals.length ? (
            <div className="flex w-full flex-col gap-2">{message.proposals.map((p) => renderProposal(message, p))}</div>
          ) : null}
          {question ? (
            <Button type="button" variant="secondary" size="sm" className="gap-1.5" disabled={sending} onClick={() => void send(question, false)}>
              <RotateCcw aria-hidden="true" />
              Try again
            </Button>
          ) : null}
          {details ? (
            <Disclosure className="text-[0.8125rem]">
              <div className="space-y-2 text-[0.8125rem] text-fg-muted">
                {message.proposals.map((p) => (
                  <p key={p.index}>
                    Confirming “{p.summary}” needs {permissionText(p.permission)}.
                  </p>
                ))}
                {message.source_refs.length ? (
                  <div>
                    <p>What the answer is based on:</p>
                    <ul className="mt-1 list-disc pl-5">
                      {sourceLabels(message.source_refs).map((label) => (
                        <li key={label}>{label}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {message.dropped.length ? (
                  <div>
                    <p>Left out by the checks:</p>
                    <ul className="mt-1 list-disc pl-5">
                      {message.dropped.map((d, i) => (
                        <li key={`${d.kind}:${d.key}:${i}`}>{droppedSentence(d)}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            </Disclosure>
          ) : null}
        </div>
      </div>
    );
  };

  const renderMessage = (message: Message, index: number) => {
    const body =
      message.role === "person" ? (
        <div className="flex justify-end">
          <p className="max-w-[85%] rounded-lg rounded-tr-sm bg-accent-soft px-3.5 py-2.5 text-sm whitespace-pre-wrap text-pretty break-words text-fg">
            <span className="sr-only">You: </span>
            {message.text}
          </p>
        </div>
      ) : (
        renderReply(message, index === messages.length - 1)
      );
    const key = `${message.id}:${message.status}`;
    return <li key={message.id}>{shown.has(key) ? body : <FadeIn key={key}>{body}</FadeIn>}</li>;
  };

  return (
    <div className={cn("flex min-h-0 flex-1 flex-col", className)}>
      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-5">
        {messages.length || outgoing ? (
          <ol aria-label="Conversation" className="flex flex-col gap-4">
            {messages.map(renderMessage)}
            {outgoing ? (
              <li className="flex flex-col items-end gap-1" aria-busy="true">
                <p className="max-w-[85%] rounded-lg rounded-tr-sm bg-accent-soft px-3.5 py-2.5 text-sm whitespace-pre-wrap text-pretty break-words text-fg opacity-80">
                  <span className="sr-only">You: </span>
                  {outgoing}
                </p>
                <span className="text-[0.75rem] text-fg-muted">Sending…</span>
              </li>
            ) : null}
          </ol>
        ) : (
          <div className="flex min-h-full flex-col items-center justify-center-safe gap-4 py-6 text-center">
            <span className="flex size-10 items-center justify-center rounded-full bg-accent-soft text-accent-strong">
              <Sparkles aria-hidden="true" className="size-5" />
            </span>
            <div className="max-w-sm">
              <p className="font-medium">Ask anything about your marketing</p>
              <p className="mt-1 text-sm text-pretty text-fg-muted">
                I can take you to any page, explain your results and words like ROAS, and pass requests to the AI team.
                Nothing is done until you confirm it.
              </p>
            </div>
            <ul aria-label="Suggested questions" className="flex max-w-md flex-wrap justify-center gap-2">
              {SUGGESTIONS.map((text) => (
                <li key={text}>
                  <button
                    type="button"
                    disabled={sending}
                    onClick={() => void send(text, false)}
                    className="rounded-full border border-border bg-surface-raised px-3 py-1.5 text-[0.8125rem] shadow-xs transition-colors duration-150 ease-soft hover:border-fg-muted/40 hover:bg-surface-muted disabled:opacity-50"
                  >
                    {text}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <form
        className="border-t border-border bg-surface-raised p-3 sm:px-4"
        onSubmit={(event) => {
          event.preventDefault();
          void send(draft, true);
        }}
      >
        {error ? (
          <p role="alert" className="mb-2 text-[0.8125rem] text-danger">
            {error}
          </p>
        ) : notice ? (
          <p role="status" className="mb-2 text-[0.8125rem] text-fg-muted">
            {notice}
          </p>
        ) : null}
        <div className="flex items-end gap-2 rounded-lg border border-border bg-surface px-3 py-2 transition-[border-color,box-shadow] duration-150 ease-soft focus-within:border-accent/50 focus-within:ring-[3px] focus-within:ring-focus/40">
          <label htmlFor={fieldId} className="sr-only">
            Message the assistant
          </label>
          <textarea
            ref={input}
            id={fieldId}
            rows={1}
            value={draft}
            maxLength={MAX_TEXT}
            aria-describedby={hintId}
            placeholder="Ask a question, or say what you need…"
            className="max-h-40 min-h-6 flex-1 resize-none [@media(max-height:500px)]:max-h-20 bg-transparent py-0.5 text-[1rem] outline-none sm:pointer-fine:text-sm [field-sizing:content] placeholder:text-fg-muted"
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !coarse) {
                event.preventDefault();
                void send(draft, true);
              }
            }}
          />
          <VoiceInput
            lang={typeof document === "undefined" ? "en-IN" : document.documentElement.lang || "en-IN"}
            disabled={sending || waiting || aiOff}
            onText={setDraft}
            onDone={(heard) => {
              if (heard) void send(heard, true);
            }}
            onProblem={setError}
          />
          <Button
            type="submit"
            size="icon-sm"
            aria-label={sending ? "Sending" : "Send"}
            disabled={!draft.trim() || sending || waiting || aiOff}
          >
            <ArrowUp aria-hidden="true" />
          </Button>
        </div>
        {/* On a short screen (sideways, or with the keyboard up) the how-to-send hint is only
            read out, so the box and the conversation keep the room. */}
        <p
          id={hintId}
          className={cn(
            "mt-1.5 text-[0.75rem] text-fg-muted",
            !aiOff && !waiting && "[@media(max-height:500px)]:sr-only",
          )}
        >
          {aiOff
            ? AI_NOT_SET_UP
            : waiting
              ? "Waiting for the reply. You can type your next message."
              : coarse
                ? "Tap the arrow to send"
                : "Enter sends · Shift + Enter adds a line"}
        </p>
      </form>
      <p role="status" aria-live="polite" className="sr-only">
        {said}
      </p>
    </div>
  );
}

/**
 * The Ask page's chat: the conversation chosen on the left, or a new one. Once the first
 * message starts it, the address names it so the list and a reload show it.
 */
export function AskConversation({
  base,
  org,
  brand,
  initial,
}: {
  base: string;
  org: string;
  brand: string;
  initial: ConversationDetail | null;
}) {
  const router = useRouter();
  const box = useRef<HTMLDivElement>(null);
  const [conversation, setConversation] = useState(initial);
  // Choosing another conversation on the left (or "New conversation") changes `initial`.
  const [from, setFrom] = useState(initial?.id ?? null);
  if ((initial?.id ?? null) !== from) {
    setFrom(initial?.id ?? null);
    setConversation(initial);
  }
  // On a phone the chat starts under the page header: opening a conversation lands on it.
  const opened = initial?.id ?? null;
  useEffect(() => {
    if (opened) landOn(box.current);
  }, [opened]);
  return (
    <div ref={box} className="flex min-h-0 flex-1 flex-col">
      <AssistantChat
        base={base}
        org={org}
        brand={brand}
        page="ask"
        conversation={conversation}
        onConversation={(next) => {
          setConversation(next);
          if (next.id !== conversation?.id) router.replace(`${base}/ask?c=${next.id}`, { scroll: false });
        }}
      />
    </div>
  );
}
