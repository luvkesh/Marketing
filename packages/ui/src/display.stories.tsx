import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "./button";
import { Badge, Card, EmptyState, InlineAlert, PageHeader, type Tone } from "./display";

const meta = {
  title: "Base/Display",
  component: Card,
} satisfies Meta<typeof Card>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Header: Story = {
  render: () => (
    <PageHeader
      title="Analytics"
      description="Calculate any KPI from the registry, with its records one click away."
      actions={<Button variant="secondary">Export</Button>}
    />
  ),
};

export const ACard: Story = {
  name: "Card",
  render: () => (
    <Card>
      <h2 className="text-base font-semibold">Website sessions</h2>
      <p className="mt-1 text-sm text-fg-muted">By week, 28 Sept 2026 to 30 Nov 2026</p>
    </Card>
  ),
};

const TONES: Tone[] = ["neutral", "info", "accent", "success", "warning", "danger"];

/** Status is always text; colour only adds to it (WCAG 1.4.1). */
export const Badges: Story = {
  render: () => (
    <div className="flex flex-wrap gap-2">
      {TONES.map((tone) => (
        <Badge key={tone} tone={tone}>
          {tone === "warning" ? "Demo data" : tone[0]?.toUpperCase() + tone.slice(1)}
        </Badge>
      ))}
    </div>
  ),
};

export const Alerts: Story = {
  render: () => (
    <div className="flex max-w-xl flex-col gap-3">
      <InlineAlert tone="info" title="Points are worked out when you look">
        Inspect one to store it and see the records behind it.
      </InlineAlert>
      <InlineAlert tone="success" title="Policy version 3 restored" />
      <InlineAlert compact tone="success" title="2 changes found." />
      <InlineAlert compact tone="danger" title="Could not read the page" />
      <InlineAlert tone="warning" title="Stale data">
        The source last synced 3 days ago; its target is 48 hours.
      </InlineAlert>
      <InlineAlert tone="danger" title="This trend cannot be shown">
        More than 120 points; choose a coarser granularity or a shorter period.
      </InlineAlert>
    </div>
  ),
};

export const Empty: Story = {
  render: () => (
    <EmptyState title="Unavailable, not zero">
      No observations for this KPI and period. Missing data is never counted as zero.
    </EmptyState>
  ),
};
