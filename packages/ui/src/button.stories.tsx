import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "./button";

const meta = {
  title: "Base/Button",
  component: Button,
  args: { children: "Save changes" },
} satisfies Meta<typeof Button>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Primary: Story = {};
export const Secondary: Story = { args: { variant: "secondary", children: "Cancel" } };
export const Ghost: Story = { args: { variant: "ghost", children: "Show details" } };
export const Danger: Story = { args: { variant: "danger", children: "Delete this organization" } };
export const Small: Story = { args: { size: "sm", children: "Inspect" } };
export const Disabled: Story = { args: { disabled: true, children: "Saving…" } };

/** ``asChild`` puts button styling on a link (navigation stays a link for assistive tech). */
export const AsLink: Story = {
  args: { asChild: true, variant: "secondary", children: <a href="#integrations">Integrations</a> },
};
