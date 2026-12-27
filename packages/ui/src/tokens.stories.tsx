import type { Meta, StoryObj } from "@storybook/react-vite";

import { Card } from "./display";

/** The design tokens (docs/UI_UX_DESIGN_SYSTEM.md §2). Switch the system colour scheme to
 * see the dark values; the tests render every story in both. */
const meta = {
  title: "Foundations/Colour tokens",
  component: Card,
} satisfies Meta<typeof Card>;

export default meta;
type Story = StoryObj<typeof meta>;

const SURFACES = [
  ["surface", "Page background"],
  ["surface-muted", "Muted areas, table stripes"],
  ["surface-raised", "Cards and menus"],
  ["accent-soft", "The selected menu item, chosen options"],
  ["border", "Hairlines and gridlines"],
] as const;

const INKS = [
  ["fg", "Text"],
  ["fg-muted", "Secondary text"],
  ["accent", "Links and primary actions"],
  ["success", "Good"],
  ["warning", "Needs attention"],
  ["danger", "Serious"],
  ["info", "Information"],
  ["chart-1", "The single-series chart line"],
] as const;

export const Surfaces: Story = {
  render: () => (
    <ul className="grid grid-cols-2 gap-3 md:grid-cols-4">
      {SURFACES.map(([name, use]) => (
        <li key={name} className="rounded-md border border-border p-3">
          <div className="h-12 rounded-sm border border-border" style={{ background: `var(--color-${name})` }} />
          <p className="mt-2 font-mono text-[0.8125rem]">--color-{name}</p>
          <p className="text-[0.8125rem] text-fg-muted">{use}</p>
        </li>
      ))}
    </ul>
  ),
};

/** Each ink as text on the page and on a card, where it must stay readable. */
export const Inks: Story = {
  render: () => (
    <div className="grid gap-3 md:grid-cols-2">
      {(["surface", "surface-raised", "accent-soft"] as const).map((surface) => (
        <div key={surface} className="rounded-md border border-border p-4" style={{ background: `var(--color-${surface})` }}>
          <p className="mb-2 font-mono text-[0.8125rem] text-fg-muted">on --color-{surface}</p>
          <ul className="flex flex-col gap-1">
            {INKS.map(([name, use]) => (
              <li key={name} className="text-sm" style={{ color: `var(--color-${name})` }}>
                {use} <span className="font-mono text-[0.75rem]">--color-{name}</span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  ),
};

/** Three soft levels: cards (xs/sm), menus and popovers (md), panels (lg). */
export const Elevation: Story = {
  render: () => (
    <ul className="grid grid-cols-2 gap-6 md:grid-cols-4">
      {(["shadow-xs", "shadow-sm", "shadow-md", "shadow-lg"] as const).map((name) => (
        <li key={name} className={`rounded-lg border border-border bg-surface-raised p-4 ${name}`}>
          <p className="font-mono text-[0.8125rem]">{name}</p>
        </li>
      ))}
    </ul>
  ),
};
