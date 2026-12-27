"use client";

import { Button, Input } from "@mos/ui";
import { CalendarArrowUp, CircleCheck } from "lucide-react";
import Link from "next/link";
import {
  type DragEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  useOptimistic,
  useState,
  useTransition,
} from "react";

import { ChannelTile } from "@/components/channel-logo";
import { channelColour, type Entry, ENTRY_STATUS, onDay, placement, timeOf } from "@/lib/calendar";
import { scrollBehavior } from "@/lib/focus";
import { STATUS_ICON } from "@/lib/calendar-icons";
import { isOverdue, TIME_PASSED, TIME_PASSED_WORDS } from "@/lib/calendar-past";
import type { FormState } from "@/lib/form";
import { useCoarsePointer } from "@/lib/pointer";
import type { PostMark } from "@/lib/publishing";
import { callFormAction } from "@/lib/recovery";
import { useHydrated } from "@/lib/use-hydrated";

export type Marks = Readonly<Record<string, PostMark>>;
export type Reschedule = (entry: string, version: number, plannedLocal: string) => Promise<FormState>;

const MISSED = TIME_PASSED_WORDS;
/** Shown while the page reloads after an app update; the person drags the entry again. */
export const MOVE_AFTER_UPDATE = "The app was just updated, so the page is reloading. Drag the entry again.";

const DRAG_TYPE = "application/x-mos-calendar-entry";
const byTime = (a: Entry, b: Entry) => a.planned_local.localeCompare(b.planned_local);

/**
 * How an entry chip is laid out: `cell` is one line in a month day, `row` is the phone's day
 * list with room for the channel and status in words, `card` is a week column's stacked card.
 */
export type ChipLayout = "cell" | "row" | "card";

type DragProps = {
  dragging?: boolean;
  onDragStart?: (event: DragEvent<HTMLAnchorElement>) => void;
  onDragEnd?: () => void;
  /** Touch screens: touch and hold a chip, then drag it (see `useMoves`). */
  onPointerDown?: (event: ReactPointerEvent<HTMLAnchorElement>) => void;
  /** Touch screens: a long press is the drag, not the browser's link menu. */
  onContextMenu?: (event: ReactMouseEvent<HTMLAnchorElement>) => void;
};

/** How long a finger rests on a chip before it lifts, and how far it may wander meanwhile. */
const HOLD_MS = 350;
const SLOP_PX = 10;
/** How near an edge of the screen (or of a scrolling box) the finger scrolls it, and how fast. */
export const EDGE_PX = 60;
const MAX_STEP_PX = 18;

/**
 * How far to scroll this frame for a finger at `at` in a box from `low` to `high`: nothing away
 * from the edges, faster the nearer the finger is to an edge (negative scrolls back).
 */
export function edgeStep(at: number, low: number, high: number, edge = EDGE_PX, max = MAX_STEP_PX): number {
  if (high - low <= edge * 2) return 0;
  if (at < low + edge) return -Math.ceil(max * Math.min(1, (low + edge - at) / edge));
  if (at > high - edge) return Math.ceil(max * Math.min(1, (at - (high - edge)) / edge));
  return 0;
}

/** The boxes around a chip that scroll on their own, nearest first. */
function scrollersOf(el: HTMLElement): HTMLElement[] {
  const found: HTMLElement[] = [];
  for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
    const style = getComputedStyle(node);
    const x = /(auto|scroll)/.test(style.overflowX) && node.scrollWidth > node.clientWidth;
    const y = /(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight;
    if (x || y) found.push(node);
  }
  return found;
}

/**
 * The top and bottom of the days a chip can be dropped on, on screen now: the page scrolls
 * while dragging only as far as these days go, not on into the forms under the calendar.
 */
function daysSpan(): { top: number; bottom: number } | null {
  let top = Infinity;
  let bottom = -Infinity;
  for (const cell of document.querySelectorAll<HTMLElement>("[data-drop-day]")) {
    const r = cell.getBoundingClientRect();
    top = Math.min(top, r.top);
    bottom = Math.max(bottom, r.bottom);
  }
  return Number.isFinite(top) ? { top, bottom } : null;
}

/** Where the page's sticky top bar ends: the finger scrolls up once it is near or over the bar. */
function topInset(): number {
  const bar = document.querySelector<HTMLElement>("body header");
  if (!bar) return 0;
  const position = getComputedStyle(bar).position;
  return position === "sticky" || position === "fixed" ? Math.max(0, bar.getBoundingClientRect().bottom) : 0;
}

/** A copy of the lifted chip that follows the finger; the chip itself stays put, dimmed. */
function ghostOf(chip: HTMLElement): HTMLElement {
  const box = chip.getBoundingClientRect();
  const ghost = chip.cloneNode(true) as HTMLElement;
  ghost.removeAttribute("id");
  ghost.removeAttribute("href");
  ghost.setAttribute("aria-hidden", "true");
  ghost.setAttribute("data-dragging", "false");
  ghost.classList.add("cal-chip-ghost");
  ghost.style.left = `${box.left}px`;
  ghost.style.top = `${box.top}px`;
  ghost.style.width = `${box.width}px`;
  document.body.appendChild(ghost);
  return ghost;
}

/** The day under a point: the cell or column that takes a dropped chip. */
function dayAt(x: number, y: number): string | null {
  const cell = document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-drop-day]");
  return cell?.dataset.dropDay ?? null;
}

/** An entry as a chip linking to its page, with its channel's tile; the accessible name says when, where and what. */
export function Chip({
  e,
  href,
  mark,
  layout = "cell",
  now,
  dragging = false,
  onDragStart,
  onDragEnd,
  onPointerDown,
  onContextMenu,
}: {
  e: Entry;
  href: string;
  mark?: PostMark;
  layout?: ChipLayout;
  /** The brand's wall clock now (lib/calendar-past nowIn): a planned entry before it is missed. */
  now?: string;
} & DragProps) {
  const status = ENTRY_STATUS[e.status];
  const overdue = now !== undefined && isOverdue(e, now, mark);
  const missed = overdue ? `, ${MISSED}` : "";
  const StatusIcon = STATUS_ICON[e.status];
  const words = layout !== "cell";
  const realm =
    e.data_realm !== "live" ? (
      <span className="cal-chip-tag" data-tone="warning">
        {e.data_realm === "demo" ? "Demo" : "Test"}
      </span>
    ) : null;
  const markTag = mark ? (
    <span className="cal-chip-tag" data-tone={mark.tone} data-testid="post-mark">
      <span className="cal-chip-tag-text">
        {words ? mark.label : mark.label.replace(/^Post /, "").replace(/^./, (c) => c.toUpperCase())}
      </span>
    </span>
  ) : null;
  // A missed entry says so in words in every layout, a month day's one-line chip too.
  const passedTag = overdue ? (
    <span className="cal-chip-tag" data-tone="warning">
      {TIME_PASSED}
    </span>
  ) : null;
  const statusTag = words ? (
    <>
      <span className="cal-chip-tag" data-tone={status.tone}>
        <StatusIcon aria-hidden="true" className="cal-chip-tag-icon" />
        <span className="cal-chip-tag-text">{status.label}</span>
      </span>
      {passedTag}
    </>
  ) : (
    passedTag
  );
  return (
    <Link
      href={href}
      aria-label={`${timeOf(e)} ${e.topic}, ${placement(e)}, ${status.label}${missed}${mark ? `, ${mark.label}` : ""}${e.data_realm === "demo" ? ", demo" : ""}`}
      title={`${timeOf(e)} · ${e.topic} · ${placement(e)} · ${status.label}${overdue ? ` · ${MISSED}` : ""}${mark ? ` · ${mark.label}` : ""}`}
      className="cal-chip"
      data-layout={layout}
      data-channel={channelColour(e.channel)}
      data-status={e.status}
      data-overdue={overdue}
      data-dragging={dragging}
      draggable={onDragStart ? true : onPointerDown ? false : undefined}
      data-touch-drag={onPointerDown ? true : undefined}
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
      onPointerDown={onPointerDown}
      onContextMenu={onContextMenu}
    >
      <ChannelTile channel={e.channel} size={layout === "cell" ? 16 : 22} className="cal-tile" />
      {layout === "card" ? (
        <span className="cal-chip-body">
          <span className="cal-chip-line">
            <span className="cal-chip-time">{timeOf(e)}</span>
            {realm}
            {statusTag}
          </span>
          <span dir="auto" className="cal-chip-topic">{e.topic}</span>
          <span className="cal-chip-where">{placement(e)}</span>
          {markTag ? <span className="cal-chip-line">{markTag}</span> : null}
        </span>
      ) : (
        <>
          <span className="cal-chip-time">{timeOf(e)}</span>
          <span dir="auto" className="cal-chip-topic">
            {e.topic}
            {words ? <span className="cal-chip-where"> · {placement(e)}</span> : null}
          </span>
          {e.status === "ready" && !words ? <CircleCheck aria-hidden="true" className="cal-chip-ready" /> : null}
          {realm}
          {markTag}
          {statusTag}
        </>
      )}
    </Link>
  );
}

/**
 * Moving entries by dragging them to another day, shared by the month and week views. The move
 * shows at once and is then saved through the entry's own edit (kept in its history); it keeps
 * the entry's time.
 */
/** Moves by drag and drop; with no `reschedule` (people who only read) nothing can be dragged. */
export function useMoves(entries: Entry[], reschedule: Reschedule | null) {
  const [shown, move] = useOptimistic(entries, (list: Entry[], to: { id: string; planned_local: string }) =>
    list.map((e) => (e.id === to.id ? { ...e, planned_local: to.planned_local } : e)).sort(byTime),
  );
  const [pending, startTransition] = useTransition();
  const [result, setResult] = useState<FormState>({});
  const [dragged, setDragged] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);

  const drop = (day: string, id: string) => {
    const e = shown.find((x) => x.id === id);
    if (!e || !reschedule || e.planned_local.slice(0, 10) === day) return;
    const plannedLocal = onDay(e, day);
    startTransition(async () => {
      move({ id, planned_local: plannedLocal });
      // A page left open across an app update reloads into the new one (the move is not saved).
      setResult(await callFormAction(() => reschedule(id, e.version, plannedLocal), MOVE_AFTER_UPDATE));
    });
  };

  const coarse = useCoarsePointer();

  /**
   * Touch and hold, then drag: the chip lifts after a short rest and a copy of it follows the
   * finger without scrolling the page, and it drops on the day under it. Near the top or bottom
   * of the screen (or the edge of a box that scrolls) the page scrolls on, so a day off the
   * screen can be reached. A finger that moves before the chip lifts is a scroll, and nothing
   * moves. The tap that ends a drag does not open the entry.
   */
  const touchDrag = (e: Entry) => (down: ReactPointerEvent<HTMLAnchorElement>) => {
    if (!down.isPrimary || down.button > 0) return;
    const chip = down.currentTarget;
    const start = { x: down.clientX, y: down.clientY };
    const finger = { ...start };
    let lifted = false;
    let target: string | null = null;
    let ghost: HTMLElement | null = null;
    let frame = 0;
    let scrollers: HTMLElement[] = [];
    let top = 0;
    const aim = () => {
      const day = dayAt(finger.x, finger.y);
      if (day !== target) {
        target = day;
        setOver(day);
      }
    };
    const scroll = () => {
      frame = 0;
      if (!lifted) return;
      let moved = false;
      for (const box of scrollers) {
        const r = box.getBoundingClientRect();
        if (finger.x < r.left || finger.x > r.right || finger.y < r.top || finger.y > r.bottom) continue;
        const dx = box.scrollWidth > box.clientWidth ? edgeStep(finger.x, r.left, r.right) : 0;
        const dy = box.scrollHeight > box.clientHeight ? edgeStep(finger.y, Math.max(r.top, top), r.bottom) : 0;
        if (dx === 0 && dy === 0) continue;
        const before = [box.scrollLeft, box.scrollTop];
        box.scrollBy(dx, dy);
        if (box.scrollLeft !== before[0] || box.scrollTop !== before[1]) moved = true;
      }
      const span = daysSpan();
      let dy = edgeStep(finger.y, top, window.innerHeight);
      // Not past the last day (or above the first): nothing below them takes a drop.
      if (span && ((dy > 0 && span.bottom <= window.innerHeight) || (dy < 0 && span.top >= top))) dy = 0;
      if (dy !== 0) {
        const before = window.scrollY;
        window.scrollBy(0, dy);
        if (window.scrollY !== before) moved = true;
      }
      if (moved) aim();
      // Keep going while the finger rests at an edge; a frame that scrolls nothing stops.
      if (moved) frame = window.requestAnimationFrame(scroll);
    };
    const timer = window.setTimeout(() => {
      lifted = true;
      scrollers = scrollersOf(chip);
      top = topInset();
      ghost = ghostOf(chip);
      setDragged(e.id);
      setResult({});
    }, HOLD_MS);
    const onMove = (m: PointerEvent) => {
      if (m.pointerId !== down.pointerId) return;
      finger.x = m.clientX;
      finger.y = m.clientY;
      if (!lifted) {
        if (Math.hypot(m.clientX - start.x, m.clientY - start.y) > SLOP_PX) finish(null);
        return;
      }
      if (ghost) ghost.style.transform = `translate3d(${finger.x - start.x}px, ${finger.y - start.y}px, 0)`;
      aim();
      if (frame === 0) frame = window.requestAnimationFrame(scroll);
    };
    const holdStill = (t: TouchEvent) => {
      if (lifted) t.preventDefault();
    };
    const swallowClick = (c: MouseEvent) => {
      c.preventDefault();
      c.stopPropagation();
    };
    const onUp = (u: PointerEvent) => {
      if (u.pointerId === down.pointerId) finish(u.type === "pointerup" ? target : null);
    };
    const finish = (day: string | null) => {
      window.clearTimeout(timer);
      if (frame !== 0) window.cancelAnimationFrame(frame);
      frame = 0;
      ghost?.remove();
      ghost = null;
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      document.removeEventListener("touchmove", holdStill);
      if (!lifted) return;
      lifted = false;
      setDragged(null);
      setOver(null);
      window.addEventListener("click", swallowClick, {
        capture: true,
        once: true,
      });
      window.setTimeout(
        () =>
          window.removeEventListener("click", swallowClick, {
            capture: true,
          }),
        400,
      );
      if (day) drop(day, e.id);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    document.addEventListener("touchmove", holdStill, { passive: false });
  };

  /** What a chip needs to be dragged. A cancelled entry stays where it is. */
  const dragProps = (e: Entry): DragProps => {
    const movable = e.status !== "cancelled" && reschedule !== null;
    if (movable && coarse) {
      return { dragging: dragged === e.id, onPointerDown: touchDrag(e), onContextMenu: (event) => event.preventDefault() };
    }
    return {
      dragging: dragged === e.id,
      onDragStart: !movable
        ? undefined
        : (event) => {
            event.dataTransfer.setData(DRAG_TYPE, e.id);
            event.dataTransfer.effectAllowed = "move";
            setDragged(e.id);
            setResult({});
          },
      onDragEnd: () => {
        setDragged(null);
        setOver(null);
      },
    };
  };

  /** What a day needs to take a dropped chip. */
  const dropProps = (day: string) => ({
    "data-drop": over === day && dragged !== null,
    "data-drop-day": reschedule ? day : undefined,
    onDragOver: (event: DragEvent<HTMLElement>) => {
      if (!event.dataTransfer.types.includes(DRAG_TYPE)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      if (over !== day) setOver(day);
    },
    onDragLeave: (event: DragEvent<HTMLElement>) => {
      if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver((now) => (now === day ? null : now));
    },
    onDrop: (event: DragEvent<HTMLElement>) => {
      event.preventDefault();
      const id = event.dataTransfer.getData(DRAG_TYPE);
      setOver(null);
      setDragged(null);
      if (id) drop(day, id);
    },
  });

  const line = (
    <p role="status" className={`min-h-5 text-[0.8125rem] ${result.error ? "text-danger" : "text-fg-muted"}`}>
      {pending
        ? "Moving…"
        : result.error
          ? `Not moved: ${[result.error, ...(result.details ?? [])].join(" ")}`
          : (result.ok ??
            (reschedule ? (
              <>
                <span className="cal-hint-drag hidden sm:inline">Drag an entry to another day to move it. It keeps its time.</span>
                <span className="cal-hint-tap">Touch and hold an entry, then drag it to another day, or tap Move under it. It keeps its time.</span>
              </>
            ) : null))}
    </p>
  );

  /** Moving without dragging (touch screens, the Move button): the same move as a drop. */
  const moveTo = (id: string, day: string) => {
    setResult({});
    drop(day, id);
  };

  return { shown, dragProps, dropProps, line, moveTo };
}

/** "Plan an entry" is on the same page: the day goes into its form. */
export function planOn(day: string) {
  const field = document.getElementById("new-date") as HTMLInputElement | null;
  if (!field) return;
  field.value = day;
  const topic = document.getElementById("new-topic");
  (topic ?? field).scrollIntoView({ block: "center", behavior: scrollBehavior() });
  topic?.focus({ preventScroll: true });
}

/**
 * Moving an entry with taps, for touch screens where a chip cannot be dragged: "Move" opens a
 * day field, and the move is the same as a drop (it keeps the entry's time and is kept in its
 * history). A cancelled entry stays where it is.
 */
export function MoveTo({ e, onMove, className = "" }: { e: Entry; onMove: (id: string, day: string) => void; className?: string }) {
  const [open, setOpen] = useState(false);
  const hydrated = useHydrated();
  if (e.status === "cancelled") return null;
  const id = `move-${e.id}`;
  if (!open) {
    return (
      <div className={className}>
        <button type="button" className="cal-move" disabled={!hydrated} onClick={() => setOpen(true)} aria-label={`Move ${e.topic} to another day`}>
          <CalendarArrowUp aria-hidden="true" className="size-4" /> Move
        </button>
      </div>
    );
  }
  const submit = (data: FormData) => {
    const day = data.get("day");
    if (typeof day === "string" && /^\d{4}-\d{2}-\d{2}$/.test(day)) {
      onMove(e.id, day);
      setOpen(false);
    }
  };
  return (
    <form className={`cal-move-form ${className}`} action={submit} aria-label={`Move ${e.topic}`}>
      <label htmlFor={id} className="sr-only">
        New day for {e.topic}
      </label>
      <Input id={id} name="day" type="date" required defaultValue={e.planned_local.slice(0, 10)} className="w-auto min-w-0 flex-1 basis-40" />
      <Button type="submit" size="sm">
        Move
      </Button>
      <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
        Cancel
      </Button>
    </form>
  );
}
