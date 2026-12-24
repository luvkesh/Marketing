"use client";

import { cn } from "@mos/ui";
import { Monitor, Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";

import { subscribe } from "@/lib/nav-state";
import { asTheme, setTheme, themeSnapshot, THEMES, type Theme } from "@/lib/preferences";

export const THEME_ICONS = { auto: Monitor, light: Sun, dark: Moon } as const;

export interface ThemeLabels {
  label: string;
  auto: string;
  light: string;
  dark: string;
  /** Shown under the switch only while System is chosen: it is about that option. */
  autoHint?: string;
}

/** The theme stored in this browser; `initial` is what the server rendered with. */
export function useTheme(initial: Theme): Theme {
  return asTheme(useSyncExternalStore(subscribe, themeSnapshot, () => (initial === "auto" ? "" : initial)));
}

/** Light, dark or auto as three buttons; the choice applies at once. */
export function ThemePicker({ initial, labels }: { initial: Theme; labels: ThemeLabels }) {
  const theme = useTheme(initial);
  return (
    <div className="flex flex-col items-start gap-3">
      <div role="radiogroup" aria-label={labels.label} className="inline-flex max-w-full flex-wrap gap-1 rounded-lg border border-border bg-surface-muted p-1">
        {THEMES.map((option) => {
          const Icon = THEME_ICONS[option];
          const chosen = option === theme;
          return (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={chosen}
              onClick={() => setTheme(option)}
              className={cn(
                "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm max-[360px]:px-2 transition-colors duration-150 ease-soft",
                chosen ? "bg-surface-raised font-medium text-fg shadow-xs" : "text-fg-muted hover:text-fg",
              )}
            >
              <Icon aria-hidden="true" className="size-4" />
              {labels[option]}
            </button>
          );
        })}
      </div>
      {theme === "auto" && labels.autoHint ? <p className="text-[0.8125rem] text-fg-muted">{labels.autoHint}</p> : null}
    </div>
  );
}
