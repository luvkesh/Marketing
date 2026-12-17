import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "./button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./dropdown-menu";
import { Kbd } from "./kbd";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "./sheet";
import { Tooltip, TooltipContent, TooltipTrigger } from "./tooltip";

const meta = {
  title: "Overlays/Tooltip and Sheet",
  component: Button,
} satisfies Meta<typeof Button>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Rendered open so its colours and name are checked. */
export const ATooltip: Story = {
  name: "Tooltip",
  render: () => (
    <div className="p-12">
      <Tooltip defaultOpen>
        <TooltipTrigger asChild>
          <Button variant="secondary">Search</Button>
        </TooltipTrigger>
        <TooltipContent>
          Find a page or a record <Kbd className="ml-1 border-surface/30 bg-transparent text-surface">⌘K</Kbd>
        </TooltipContent>
      </Tooltip>
    </div>
  ),
};

export const ASheet: Story = {
  name: "Sheet",
  render: () => (
    <Sheet defaultOpen>
      <SheetTrigger asChild>
        <Button variant="secondary">Open the panel</Button>
      </SheetTrigger>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>Where this number comes from</SheetTitle>
          <SheetDescription>Website sessions, Google Analytics, synced 2 hours ago.</SheetDescription>
        </SheetHeader>
        <p className="px-5 text-sm">The panel slides in from the side; Escape or the backdrop closes it.</p>
      </SheetContent>
    </Sheet>
  ),
};

export const AMenu: Story = {
  name: "Menu",
  render: () => (
    <div className="h-56">
      <DropdownMenu defaultOpen modal={false}>
        <DropdownMenuTrigger asChild>
          <Button variant="secondary">Your account</Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          <DropdownMenuLabel>owner@example.test · Owner</DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem>Team</DropdownMenuItem>
          <DropdownMenuItem>Sign out</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  ),
};
