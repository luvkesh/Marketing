"use client";

import {
  Badge,
  Button,
  placeValue,
  Sheet,
  SHEET_KEY,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
  writePlace,
} from "@mos/ui";
import { MessagesSquare, Plus } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState, useSyncExternalStore } from "react";

import { AssistantChat } from "@/components/assistant-chat";
import { ScreenPointer } from "@/components/screen-pointer";
import { ASSISTANT_NAME, ASSISTANT_ROLE, assistantShortcut, type ConversationDetail, pagePath } from "@/lib/assistant";
import { cookieValue } from "@/lib/nav-state";
import { announceOpen, closeWhenOtherOpens } from "@/lib/overlays";
import { notePage, readScreen, recentPages, type ScreenItem } from "@/lib/screen";

const noSubscription = () => () => {};

/**
 * The open conversation's id, kept in a session cookie (gone when the browser closes; never
 * localStorage or sessionStorage: tools/semgrep/mos.yaml mos-web-no-browser-storage). The id
 * is not a secret: the API only shows a conversation to the person who owns it.
 */
function stored(key: string): string | null {
  return cookieValue(document.cookie, key) || null;
}

function store(key: string, id: string | null) {
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  document.cookie = id
    ? `${key}=${encodeURIComponent(id)}; Path=/; SameSite=Lax${secure}`
    : `${key}=; Path=/; Max-Age=0; SameSite=Lax${secure}`;
}

/**
 * The assistant on every brand page (docs/UI_UX_DESIGN_SYSTEM.md §3): the floating button at
 * the bottom right ("Chief Mo, your CMO"), or ⌘J / Ctrl J, opens a panel from the right with the chat. The conversation stays while
 * the person moves between pages and until the browser closes; "New conversation" starts afresh.
 */
export function AssistantDrawer({
  base,
  demo,
  label = ASSISTANT_NAME,
  role = ASSISTANT_ROLE,
  closeLabel = `Close ${ASSISTANT_NAME}`,
}: {
  base: string;
  demo: boolean;
  /** The assistant's name and what it is, in the person's language. */
  label?: string;
  role?: string;
  closeLabel?: string;
}) {
  const [, , org = "", , brand = ""] = base.split("/");
  const key = `mos.assistant.${brand}`;
  const pathname = usePathname();
  const inputId = useId();
  const [open, setOpen] = useState(false);
  const [conversation, setConversation] = useState<ConversationDetail | null>(null);
  // The element a reply points at, while the ring shows; and the sentence when it is gone.
  const [pointing, setPointing] = useState<ScreenItem | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const page = pagePath(pathname, base);
  useEffect(() => notePage(page), [page]);
  const shortcut = useSyncExternalStore(
    noSubscription,
    () => assistantShortcut(navigator.platform),
    () => "Ctrl J",
  );

  const remember = (next: ConversationDetail | null) => {
    setConversation(next);
    store(key, next?.id ?? null);
  };

  /** The conversation this tab had open, read again when the panel opens after a reload. */
  const restore = async () => {
    const id = conversation ? null : stored(key);
    if (!id) return;
    try {
      const response = await fetch(`${base}/ask/conversations/${id}`, { cache: "no-store" });
      if (response.ok) {
        const found = (await response.json()) as ConversationDetail;
        setConversation((current) => current ?? found);
      } else if (response.status === 404) {
        store(key, null);
      }
    } catch {
      // Starts empty; the person can open Ask for earlier conversations.
    }
  };

  const change = (next: boolean) => {
    setOpen(next);
    // Kept in the address (`#sheet=ask`), so a Refresh opens Ask again (packages/ui place.ts).
    if (next) writePlace(SHEET_KEY, "ask");
    else if (placeValue(SHEET_KEY) === "ask") writePlace(SHEET_KEY, null);
    if (next) {
      announceOpen("ask");
      void restore();
    }
  };

  const toggle = useRef(() => {});
  const closedForOther = useRef(false);
  const openNow = useRef(false);
  const askButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    toggle.current = () => change(!open);
    openNow.current = open;
  });
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "j") {
        event.preventDefault();
        toggle.current();
      }
    };
    window.addEventListener("keydown", onKey);
    const stop = closeWhenOtherOpens("ask", () => {
      // The palette is opening on top: focus stays in it, not back on the Ask button. Only when
      // Ask was open: a flag left from a palette opened over a closed Ask would keep the next
      // real close from returning focus to the Ask button.
      if (!openNow.current) return;
      closedForOther.current = true;
      setOpen(false);
    });
    return () => {
      window.removeEventListener("keydown", onKey);
      stop();
    };
  }, []);

  // A page shows (a Refresh, or another page while Ask is open): open Ask as the address says,
  // and keep it in the new page's address while it stays open.
  useEffect(() => {
    if (openNow.current) writePlace(SHEET_KEY, "ask");
    else if (placeValue(SHEET_KEY) === "ask") toggle.current();
  }, [pathname]);

  const focusInput = () => document.getElementById(inputId)?.focus();
  const panel = useRef<HTMLDivElement>(null);

  return (
    <>
    <Sheet open={open} onOpenChange={change}>
      <SheetTrigger asChild ref={askButton}>
        {/* Floats at the bottom right of every brand page (owner, 2026-12-29: "a floating
            Chatbot available on every screen"); library part mos-chief-fab. */}
        <button
          type="button"
          className="mos-chief-fab"
          aria-keyshortcuts="Control+J Meta+J"
          aria-label={`${label}, ${role}`}
          title={`${label}, ${role} · ${shortcut}`}
        >
          {/* eslint-disable-next-line @next/next/no-img-element -- a small static picture, like the menu's */}
          <img className="mos-chief-mark" src="/art/icons/chief-mo.webp" alt="" aria-hidden="true" />
          <span>
            <span className="mos-chief-name">{label}</span>
            <span className="mos-chief-hint" aria-hidden="true">
              {role} · {shortcut}
            </span>
          </span>
        </button>
      </SheetTrigger>
      <SheetContent
        side="right"
        closeLabel={closeLabel}
        ref={panel}
        className="h-dvh gap-0 overflow-hidden p-0 sm:w-[30rem]"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          // On phones and tablets focusing the box would bring the keyboard up over the panel
          // before the person asked to type: focus goes to the panel itself there.
          if (window.matchMedia("(pointer: coarse)").matches) panel.current?.focus();
          else focusInput();
        }}
        onCloseAutoFocus={(event) => {
          // Back to the Ask button, so the keyboard keeps its place (Radix's own return lands on
          // the page). Not when the palette opened on top: focus stays in it.
          event.preventDefault();
          if (!closedForOther.current) askButton.current?.focus();
          closedForOther.current = false;
        }}
      >
        {/* On phones the header is two short rows (title, then icon buttons) so the chat keeps
            the room; the description is still read out. On short screens (a phone or small
            tablet held sideways, or with the keyboard up) it is one row, whatever the width. */}
        <SheetHeader className="gap-2 border-b border-border pb-4 max-sm:gap-1.5 max-sm:p-4 max-sm:pr-12 max-sm:pb-3 [@media(max-height:500px)]:flex-row [@media(max-height:500px)]:flex-wrap [@media(max-height:500px)]:items-center [@media(max-height:500px)]:gap-x-3 [@media(max-height:500px)]:gap-y-1 [@media(max-height:500px)]:py-2 [@media(max-height:500px)]:pl-4">
          <div className="flex flex-wrap items-center gap-2">
            <SheetTitle>{label}</SheetTitle>
            <span className="text-sm text-fg-muted">{role}</span>
            {demo ? <Badge tone="warning">Demo data</Badge> : null}
          </div>
          <SheetDescription className="max-sm:sr-only [@media(max-height:500px)]:sr-only">Say anything: ask about your marketing, get a report, change a setting or hand work to your AI team.</SheetDescription>
          <div className="mt-1 flex flex-wrap gap-2 max-sm:mt-0 [@media(max-height:500px)]:mt-0">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={!conversation}
              onClick={() => {
                remember(null);
                focusInput();
              }}
            >
              <Plus aria-hidden="true" />
              <span>
                New<span className="max-sm:sr-only [@media(max-height:500px)]:sr-only"> conversation</span>
              </span>
            </Button>
            <Button asChild variant="ghost" size="sm">
              <Link href={`${base}/ask`} onClick={() => setOpen(false)}>
                <MessagesSquare aria-hidden="true" />
                <span>
                  All<span className="max-sm:sr-only [@media(max-height:500px)]:sr-only"> conversations</span>
                </span>
              </Link>
            </Button>
          </div>
        </SheetHeader>
        <AssistantChat
          base={base}
          org={org}
          brand={brand}
          page={page}
          conversation={conversation?.brand_id === brand ? conversation : null}
          onConversation={remember}
          onNavigate={() => setOpen(false)}
          inputId={inputId}
          look={() => ({ screen: readScreen(document.getElementById("main")), recent: recentPages(page) })}
          onPoint={(target) => {
            setNotice(null);
            change(false);
            setPointing(target);
          }}
          notice={notice}
        />
      </SheetContent>
    </Sheet>
    {pointing ? (
      <ScreenPointer
        key={pointing.ref}
        target={pointing}
        onDone={() => setPointing(null)}
        onMissing={() => {
          setPointing(null);
          setNotice(`“${pointing.text}” is not on this page any more.`);
          change(true);
        }}
      />
    ) : null}
    </>
  );
}
