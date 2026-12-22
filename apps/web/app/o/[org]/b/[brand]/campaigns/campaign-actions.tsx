"use client";

import { CircleX, Pause, Pencil, Repeat2, type LucideIcon } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

const ICONS: Record<string, LucideIcon> = { repeat: Repeat2, edit: Pencil, hold: Pause, cancel: CircleX };

export interface ActionPanel {
  key: string;
  /** The pill's words, e.g. "Repeat" or "Cancel…". */
  label: string;
  icon: keyof typeof ICONS;
  content: ReactNode;
}

/**
 * A campaign's actions as one row of pills. Actions that need nothing more (Start) are
 * passed as `children`; the others open one panel at a time under the row (`initial` opens
 * one from the start, e.g. the edit form a link asked for).
 */
export function CampaignActions({ panels, children, initial }: { panels: ActionPanel[]; children?: ReactNode; initial?: string }) {
  const [open, setOpen] = useState<string | null>(initial ?? null);
  const id = useId();
  return (
    <>
      <div className="camp-actions">
        {children}
        {panels.map((p) => {
          const Icon = ICONS[p.icon]!;
          return (
            <button
              key={p.key}
              type="button"
              className="camp-pill"
              aria-expanded={open === p.key}
              aria-controls={`${id}-${p.key}`}
              onClick={() => setOpen((o) => (o === p.key ? null : p.key))}
            >
              <Icon aria-hidden />
              {p.label}
            </button>
          );
        })}
      </div>
      {panels.map((p) =>
        open === p.key ? (
          <div key={p.key} id={`${id}-${p.key}`} className="camp-panel">
            {p.content}
          </div>
        ) : null,
      )}
    </>
  );
}
