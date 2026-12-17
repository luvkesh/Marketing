/** Motion timings (docs/UI_UX_DESIGN_SYSTEM.md §2): 150–250 ms with a soft ease-out. */
export const DURATION = { fast: 0.15, base: 0.2, slow: 0.25 } as const;
export const EASE_SOFT = [0.2, 0.8, 0.2, 1] as const;
