"use client";

import { CircleCheck } from "lucide-react";
import Link from "next/link";
import { type DragEvent, useOptimistic, useState, useTransition } from "react";

import { ChannelTile } from "@/components/channel-logo";
import { channelColour, type Entry, ENTRY_STATUS, onDay, placement, timeOf } from "@/lib/calendar";
import { STATUS_ICON } from "@/lib/calendar-icons";
import { isOverdue, TIME_PASSED, TIME_PASSED_WORDS } from "@/lib/calendar-past";
import type { FormState } from "@/lib/form";
import type { PostMark } from "@/lib/publishing";

export type Marks = Readonly<Record<string, PostMark>>;
export type Reschedule = (entry: string, version: number, plannedLocal: string) => Promise<FormState>;

const MISSED = TIME_PASSED_WORDS;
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
};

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
      {words ? mark.label : mark.label.replace(/^Post /, "").replace(/^./, (c) => c.toUpperCase())}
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
        {status.label}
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
      draggable={onDragStart ? true : undefined}
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
    >
      <ChannelTile channel={e.channel} size={layout === "cell" ? 16 : 22} className="cal-tile" />
      {layout === "card" ? (
        <span className="cal-chip-body">
          <span className="cal-chip-line">
            <span className="cal-chip-time">{timeOf(e)}</span>
            {realm}
            {statusTag}
          </span>
          <span className="cal-chip-topic">{e.topic}</span>
          <span className="cal-chip-where">{placement(e)}</span>
          {markTag ? <span className="cal-chip-line">{markTag}</span> : null}
        </span>
      ) : (
        <>
          <span className="cal-chip-time">{timeOf(e)}</span>
          <span className="cal-chip-topic">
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
      setResult(await reschedule(id, e.version, plannedLocal));
    });
  };

  /** What a chip needs to be dragged. A cancelled entry stays where it is. */
  const dragProps = (e: Entry): DragProps => ({
    dragging: dragged === e.id,
    onDragStart:
      e.status === "cancelled" || !reschedule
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
  });

  /** What a day needs to take a dropped chip. */
  const dropProps = (day: string) => ({
    "data-drop": over === day && dragged !== null,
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
    <p role="status" className={`min-h-5 text-[13px] ${result.error ? "text-danger" : "text-fg-muted"}`}>
      {pending
        ? "Moving…"
        : result.error
          ? `Not moved: ${[result.error, ...(result.details ?? [])].join(" ")}`
          : (result.ok ?? <span className="hidden sm:inline">Drag an entry to another day to move it. It keeps its time.</span>)}
    </p>
  );

  return { shown, dragProps, dropProps, line };
}

/** "Plan an entry" is on the same page: the day goes into its form. */
export function planOn(day: string) {
  const field = document.getElementById("new-date") as HTMLInputElement | null;
  if (!field) return;
  field.value = day;
  const topic = document.getElementById("new-topic");
  (topic ?? field).scrollIntoView({ block: "center", behavior: "smooth" });
  topic?.focus({ preventScroll: true });
}
