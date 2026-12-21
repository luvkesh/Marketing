"use client";

import { THEME_ICONS, useTheme } from "@/components/theme-picker";
import { setTheme, THEMES, type Theme } from "@/lib/preferences";

const NAMES: Record<Theme, string> = { auto: "System", light: "Light", dark: "Dark" };
const HINTS: Record<Theme, string> = {
  auto: "System: follow this device",
  light: "Light",
  dark: "Dark",
};

/**
 * Light, dark or auto in the landing page's header. It is the same choice as in the app
 * (the `mos.theme` cookie, lib/preferences.ts), so it carries over after sign-in. Wide
 * screens get three small buttons; a phone gets one button that steps to the next choice.
 */
export function LandingTheme({ initial }: { initial: Theme }) {
  const theme = useTheme(initial);
  const next = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length] ?? "auto";
  const Current = THEME_ICONS[theme];
  return (
    <>
      <div role="radiogroup" aria-label="Colour theme" className="sg-theme">
        {THEMES.map((option) => {
          const Icon = THEME_ICONS[option];
          return (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={option === theme}
              aria-label={HINTS[option]}
              title={HINTS[option]}
              onClick={() => setTheme(option)}
              className="sg-theme-btn"
            >
              <Icon aria-hidden="true" className="size-4" />
            </button>
          );
        })}
      </div>
      <button
        type="button"
        aria-label={`Colour theme: ${NAMES[theme]}. Switch to ${NAMES[next]}`}
        title={`Theme: ${NAMES[theme]}`}
        onClick={() => setTheme(next)}
        className="sg-theme-btn sg-theme-step"
      >
        <Current aria-hidden="true" className="size-[18px]" />
      </button>
    </>
  );
}
