import type { Meta, StoryObj } from "@storybook/react-vite";

import { Disclosure } from "./disclosure";
import { Kbd } from "./kbd";
import { Skeleton } from "./skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./tabs";
import { Term } from "./term";

const meta = {
  title: "Progressive disclosure",
  component: Disclosure,
  args: { children: null },
} satisfies Meta<typeof Disclosure>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Key facts first; the rest one click away. */
export const Closed: Story = {
  render: () => (
    <div className="max-w-md">
      <p className="text-sm">Spend this month: ₹42,000 of ₹60,000.</p>
      <Disclosure className="mt-2">
        <p className="text-sm text-fg-muted">Google Ads ₹30,000, Meta ₹12,000. Synced 2 hours ago.</p>
      </Disclosure>
    </div>
  ),
};

export const Open: Story = {
  render: () => (
    <Disclosure defaultOpen label="Show the formula" openLabel="Hide the formula">
      <p className="font-mono text-sm">clicks ÷ impressions</p>
    </Disclosure>
  ),
};

/** Optional form fields: a closed panel stays in the page, hidden, so its fields still submit. */
export const KeepsFormFields: Story = {
  render: () => (
    <form className="flex max-w-sm flex-col gap-3">
      <label className="flex flex-col gap-1 text-sm">
        Name
        <input name="name" className="rounded-md border border-border px-2 py-1" />
      </label>
      <Disclosure keepMounted label="More options" openLabel="Fewer options">
        <label className="flex flex-col gap-1 text-sm">
          Priority
          <input name="priority" defaultValue="3" className="rounded-md border border-border px-2 py-1" />
        </label>
      </Disclosure>
    </form>
  ),
};

/** A plain word with the platform's own term in its tooltip. */
export const PlainWord: Story = {
  render: () => (
    <p className="text-sm">
      Of the people who saw the ad,{" "}
      <Term term="CTR (click-through rate)" explanation="The share of people who saw the ad and clicked it.">
        how many clicked
      </Term>{" "}
      went up this week.
    </p>
  ),
};

export const Loading: Story = {
  render: () => (
    <div className="flex max-w-sm flex-col gap-2">
      <p className="text-sm text-fg-muted">Loading…</p>
      <Skeleton className="h-4 w-3/4" />
      <Skeleton className="h-4 w-1/2" />
      <Skeleton className="h-24 w-full" />
    </div>
  ),
};

export const ATabs: Story = {
  name: "Tabs",
  render: () => (
    <Tabs defaultValue="overview">
      <TabsList aria-label="Campaign sections">
        <TabsTrigger value="overview">Overview</TabsTrigger>
        <TabsTrigger value="results">Results</TabsTrigger>
        <TabsTrigger value="history">History</TabsTrigger>
      </TabsList>
      <TabsContent value="overview">
        <p className="text-sm">
          Press <Kbd>←</Kbd> or <Kbd>→</Kbd> to move between tabs.
        </p>
      </TabsContent>
      <TabsContent value="results">Results</TabsContent>
      <TabsContent value="history">History</TabsContent>
    </Tabs>
  ),
};
